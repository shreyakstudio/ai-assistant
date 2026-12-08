"""
Tests for the RAG pipeline: sample documents, chunking, ingestion and
retrieval.

- Most tests use a fake embedder (tests/db_helpers.py), so they need no
  model download.
- RealModelRetrievalTests use the real BAAI/bge-small-en-v1.5 model and
  the documents ingested into the TEST database. They are skipped until
  `python ingest_documents.py --target test` has been run.
- Database tests use TEST_DATABASE_URL inside a rolled-back transaction.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from db_helpers import (  # noqa: E402
    TestDatabaseCase,
    fake_embed_documents,
    fake_embedding,
    requires_test_database,
)
from services import rag_service  # noqa: E402


EXPECTED_DOCUMENTS = {
    "payment_policy.md": "Payment Policy",
    "refund_policy.md": "Refund Policy",
    "login_troubleshooting_guide.md": "Login Troubleshooting Guide",
    "account_policy.md": "Account Policy",
}


def write_documents(directory: Path, documents: dict):
    for filename, text in documents.items():
        (directory / filename).write_text(text, encoding="utf-8")


def sample_document(title, sections):
    body = "\n\n".join(f"## {heading}\n\n{text}" for heading, text in sections)
    return f"# {title}\n\n> FICTIONAL SAMPLE POLICY.\n\n{body}\n"


# ---------------------------------------------------------------
# The sample documents and chunking (no database)
# ---------------------------------------------------------------

class SampleDocumentTests(unittest.TestCase):

    def test_four_documents_exist(self):
        files = {p.name for p in rag_service.KNOWLEDGE_BASE_DIR.glob("*.md")}
        self.assertEqual(files, set(EXPECTED_DOCUMENTS))

    def test_every_document_is_labelled_fictional(self):
        for filename in EXPECTED_DOCUMENTS:
            text = (rag_service.KNOWLEDGE_BASE_DIR / filename).read_text()
            # Join the banner's "> " lines into one sentence
            joined = " ".join(line.lstrip("> ").strip()
                              for line in text.splitlines())
            self.assertIn("FICTIONAL SAMPLE POLICY", joined, filename)
            self.assertIn("NOT an actual policy of West Coast Technologies LLP",
                          joined, filename)

    def test_policy_text_can_be_quoted_safely(self):
        """
        If the AI quotes a policy sentence, the safety check must not
        mistake it for a claim that an action was completed (for example
        "has been approved"). Timelines are checked against the
        document itself, as they would be against retrieved chunks.
        """
        from services.ai_service import contains_unsupported_claim

        for filename in EXPECTED_DOCUMENTS:
            text = (rag_service.KNOWLEDGE_BASE_DIR / filename).read_text()
            self.assertFalse(contains_unsupported_claim(text, text), filename)


class ChunkingTests(unittest.TestCase):

    def test_real_documents_chunk_sizes_and_titles(self):
        for filename, expected_title in EXPECTED_DOCUMENTS.items():
            text = (rag_service.KNOWLEDGE_BASE_DIR / filename).read_text()
            title, chunks = rag_service.chunk_document(text)

            self.assertEqual(title, expected_title)
            self.assertGreaterEqual(len(chunks), 3)
            for chunk in chunks:
                self.assertTrue(chunk.startswith(f"{expected_title} - "))
                self.assertGreaterEqual(len(chunk), rag_service.MIN_CHUNK_CHARS)
                self.assertLessEqual(len(chunk),
                                     rag_service.MAX_CHUNK_CHARS + 100)

    def test_banner_is_not_policy_content(self):
        text = (rag_service.KNOWLEDGE_BASE_DIR / "refund_policy.md").read_text()
        _, chunks = rag_service.chunk_document(text)
        self.assertFalse(any("FICTIONAL SAMPLE" in chunk for chunk in chunks))

    def test_short_sections_are_merged(self):
        text = sample_document("Doc", [("Short A", "Tiny."),
                                       ("Long B", "word " * 60)])
        _, chunks = rag_service.chunk_document(text)

        self.assertEqual(len(chunks), 1)
        self.assertTrue(chunks[0].startswith("Doc - Short A / Long B"))

    def test_long_sections_are_split_at_paragraphs(self):
        paragraphs = "\n\n".join(f"Paragraph {n}. " + "text " * 100
                                 for n in range(4))
        text = sample_document("Doc", [("Long", paragraphs)])
        _, chunks = rag_service.chunk_document(text)

        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertTrue(chunk.startswith("Doc - Long"))
            self.assertLessEqual(len(chunk), rag_service.MAX_CHUNK_CHARS + 50)

    def test_document_without_title_is_rejected(self):
        with self.assertRaises(ValueError):
            rag_service.chunk_document("## Section\n\nText without a title.")


# ---------------------------------------------------------------
# Ingestion (test database, fake embedder)
# ---------------------------------------------------------------

@requires_test_database
class IngestionTests(TestDatabaseCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from models import Document, DocumentChunk

        cls.Document = Document
        cls.DocumentChunk = DocumentChunk

    def setUp(self):
        super().setUp()
        self.folder = tempfile.TemporaryDirectory()
        self.directory = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)

    def ingest(self, embed=fake_embed_documents):
        return rag_service.ingest_documents(
            self.session, self.directory, embed=embed)

    def get_document(self, filename):
        from sqlalchemy import select
        return self.session.scalar(
            select(self.Document).where(self.Document.filename == filename))

    def test_stores_documents_chunks_and_384_dimension_embeddings(self):
        write_documents(self.directory, {
            "test_alpha.md": sample_document("Alpha Policy", [
                ("Rules", "Alpha rules apply to every customer. " * 8),
                ("Timelines", "Alpha requests take 4 business days. " * 8)]),
        })

        summary = self.ingest()

        self.assertEqual(summary["added"], ["test_alpha.md"])
        document = self.get_document("test_alpha.md")
        self.assertEqual(document.title, "Alpha Policy")
        self.assertEqual(len(document.chunks), 2)
        for chunk in document.chunks:
            self.assertEqual(len(chunk.embedding), 384)
            self.assertTrue(chunk.content.startswith("Alpha Policy - "))

    def test_running_twice_creates_no_duplicates(self):
        write_documents(self.directory, {
            "test_alpha.md": sample_document("Alpha Policy", [
                ("Rules", "Alpha rules apply to every customer. " * 8)]),
        })

        self.ingest()
        chunk_ids = [c.id for c in self.get_document("test_alpha.md").chunks]
        summary = self.ingest()

        self.assertEqual(summary["unchanged"], ["test_alpha.md"])
        self.assertEqual(summary["added"], [])
        self.assertEqual(
            [c.id for c in self.get_document("test_alpha.md").chunks],
            chunk_ids)

    def test_changed_document_replaces_only_its_own_chunks(self):
        write_documents(self.directory, {
            "test_alpha.md": sample_document("Alpha Policy", [
                ("Rules", "Old alpha rules. " * 20)]),
            "test_beta.md": sample_document("Beta Policy", [
                ("Rules", "Beta rules never change. " * 20)]),
        })
        self.ingest()
        beta_chunk_ids = [c.id for c in self.get_document("test_beta.md").chunks]

        write_documents(self.directory, {
            "test_alpha.md": sample_document("Alpha Policy", [
                ("Rules", "New alpha rules. " * 20)]),
        })
        summary = self.ingest()

        self.assertEqual(summary["updated"], ["test_alpha.md"])
        self.assertEqual(summary["unchanged"], ["test_beta.md"])
        alpha = self.get_document("test_alpha.md")
        self.assertEqual(len(alpha.chunks), 1)
        self.assertIn("New alpha rules", alpha.chunks[0].content)
        self.assertEqual(
            [c.id for c in self.get_document("test_beta.md").chunks],
            beta_chunk_ids)

    def test_documents_not_in_the_folder_are_not_touched(self):
        unrelated = self.Document(title="Unrelated", filename="unrelated_test.md")
        unrelated.chunks.append(self.DocumentChunk(
            content="Unrelated text", embedding=fake_embedding("unrelated")))
        self.session.add(unrelated)
        self.session.flush()

        write_documents(self.directory, {
            "test_alpha.md": sample_document("Alpha Policy", [
                ("Rules", "Alpha rules. " * 20)]),
        })
        self.ingest()

        kept = self.get_document("unrelated_test.md")
        self.assertIsNotNone(kept)
        self.assertEqual(len(kept.chunks), 1)

    def test_embedding_failure_saves_nothing(self):
        from services.embedding_service import EmbeddingUnavailableError

        write_documents(self.directory, {
            "test_alpha.md": sample_document("Alpha Policy", [
                ("Rules", "Alpha rules. " * 20)]),
        })
        failing = MagicMock(side_effect=EmbeddingUnavailableError("no model"))

        with self.assertRaises(EmbeddingUnavailableError):
            self.ingest(embed=failing)

        self.assertIsNone(self.get_document("test_alpha.md"))

    def test_wrong_embedding_size_is_rejected(self):
        write_documents(self.directory, {
            "test_alpha.md": sample_document("Alpha Policy", [
                ("Rules", "Alpha rules. " * 20)]),
        })

        with self.assertRaises(Exception):
            self.ingest(embed=lambda texts: [[0.1] * 383 for _ in texts])

        self.assertIsNone(self.get_document("test_alpha.md"))


# ---------------------------------------------------------------
# Retrieval (test database, fake embedder)
# ---------------------------------------------------------------

@requires_test_database
class RetrievalTests(TestDatabaseCase):

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        directory = Path(folder.name)

        write_documents(directory, {
            "test_zebra.md": sample_document("Zebra Policy", [
                ("Zebra Stripes", "zebra stripes zebra stripes " * 10),
                ("Zebra Food", "zebra grass zebra grass " * 10)]),
            "test_ocean.md": sample_document("Ocean Guide", [
                ("Ocean Waves", "ocean waves ocean waves " * 10)]),
        })
        rag_service.ingest_documents(self.session, directory,
                                     embed=fake_embed_documents)

    def retrieve(self, query, **options):
        return rag_service.retrieve_chunks(
            self.session, query, embed=fake_embedding, **options)

    def test_closest_chunks_first_with_title_and_filename(self):
        chunks = self.retrieve("zebra stripes", max_distance=0.9)

        self.assertEqual(chunks[0]["filename"], "test_zebra.md")
        self.assertEqual(chunks[0]["title"], "Zebra Policy")
        self.assertIn("Zebra Stripes", chunks[0]["content"])
        distances = [c["distance"] for c in chunks]
        self.assertEqual(distances, sorted(distances))

    def test_returns_at_most_top_k(self):
        chunks = self.retrieve("zebra ocean policy guide", max_distance=2.0)
        self.assertLessEqual(len(chunks), rag_service.TOP_K)

    def test_irrelevant_query_returns_nothing(self):
        chunks = self.retrieve("pizza delivery tonight")
        self.assertEqual(chunks, [])

    def test_threshold_filters_weak_matches(self):
        strict = self.retrieve("zebra", max_distance=0.01)
        relaxed = self.retrieve("zebra", max_distance=0.9)

        self.assertEqual(strict, [])
        self.assertGreater(len(relaxed), 0)
        for chunk in relaxed:
            self.assertLessEqual(chunk["distance"], 0.9)

    def test_find_policy_context_statuses(self):
        found, status = rag_service.find_policy_context(
            self.session, "zebra stripes zebra stripes", embed=fake_embedding)
        self.assertEqual(status, "found")
        self.assertGreater(len(found), 0)

        none, status = rag_service.find_policy_context(
            self.session, "pizza delivery tonight", embed=fake_embedding)
        self.assertEqual((none, status), ([], "no_relevant_policy"))


class SourceAndFailureTests(unittest.TestCase):
    """No database needed."""

    def test_sources_are_unique_labelled_and_in_order(self):
        chunks = [
            {"title": "Refund Policy", "filename": "refund_policy.md"},
            {"title": "Refund Policy", "filename": "refund_policy.md"},
            {"title": "Payment Policy", "filename": "payment_policy.md"},
        ]
        self.assertEqual(rag_service.sources_from_chunks(chunks), [
            {"title": "Refund Policy", "filename": "refund_policy.md",
             "label": "Fictional sample policy"},
            {"title": "Payment Policy", "filename": "payment_policy.md",
             "label": "Fictional sample policy"},
        ])

    def test_no_chunks_means_no_sources(self):
        self.assertEqual(rag_service.sources_from_chunks([]), [])

    def test_embedding_failure_is_reported_as_unavailable(self):
        from services.embedding_service import EmbeddingUnavailableError

        session = MagicMock()
        failing = MagicMock(side_effect=EmbeddingUnavailableError("no model"))

        with patch("builtins.print"):
            chunks, status = rag_service.find_policy_context(
                session, "refund", embed=failing)

        self.assertEqual((chunks, status), ([], "unavailable"))

    def test_database_failure_is_reported_as_unavailable(self):
        from sqlalchemy.exc import OperationalError

        session = MagicMock()
        session.execute.side_effect = OperationalError("SELECT", {}, Exception())

        with patch("builtins.print"):
            chunks, status = rag_service.find_policy_context(
                session, "refund", embed=fake_embedding)

        self.assertEqual((chunks, status), ([], "unavailable"))


# ---------------------------------------------------------------
# Real model on the real sample documents
# ---------------------------------------------------------------

def real_documents_ingested() -> bool:
    """True if the test database holds the four sample documents."""
    from db_helpers import DATABASES_CONFIGURED

    if not DATABASES_CONFIGURED:
        return False

    try:
        from sqlalchemy import create_engine, func, select

        import init_db
        from models import Document

        engine = create_engine(init_db.choose_database_url("test"))
        try:
            with engine.connect() as connection:
                count = connection.scalar(
                    select(func.count()).select_from(Document)
                    .where(Document.filename.in_(EXPECTED_DOCUMENTS)))
        finally:
            engine.dispose()

        return count == len(EXPECTED_DOCUMENTS)

    except Exception:
        return False


@unittest.skipUnless(real_documents_ingested(),
                     "Run `python ingest_documents.py --target test` first")
class RealModelRetrievalTests(TestDatabaseCase):
    """Uses BAAI/bge-small-en-v1.5 on the sample documents."""

    def test_embedding_has_384_dimensions(self):
        from services import embedding_service

        self.assertEqual(len(embedding_service.embed_query("refund")), 384)
        self.assertEqual(
            [len(v) for v in embedding_service.embed_documents(["a", "b"])],
            [384, 384])

    def test_questions_find_the_right_document(self):
        cases = {
            "I was charged twice for my order": "payment_policy.md",
            "My refund was approved but I still haven't received it":
                "refund_policy.md",
            "I want to cancel my subscription": "refund_policy.md",
            "My account is locked and I can't log in":
                "login_troubleshooting_guide.md",
            "How do I change the email address on my account?":
                "account_policy.md",
        }
        for question, filename in cases.items():
            chunks = rag_service.retrieve_chunks(self.session, question)
            self.assertTrue(chunks, question)
            self.assertEqual(chunks[0]["filename"], filename, question)

    def test_unrelated_questions_find_nothing(self):
        for question in ["The PDF export button shows an error",
                         "Your app is completely down",
                         "Can you recommend a good pizza place?"]:
            self.assertEqual(
                rag_service.retrieve_chunks(self.session, question), [],
                question)

    def test_refund_timeline_is_retrieved(self):
        chunks = rag_service.retrieve_chunks(
            self.session, "How long does an approved refund take?")
        self.assertTrue(any("5–7 business days" in c["content"]
                            for c in chunks))


if __name__ == "__main__":
    unittest.main()
