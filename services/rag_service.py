"""
Retrieval-augmented generation (RAG) over the sample policy documents.

The documents in knowledge_base/ are FICTIONAL SAMPLE POLICIES written
for this internship project. They are not real company policies.

Three parts:
1. Chunking:  split each Markdown document into sections.
2. Ingestion: embed each chunk and store it in PostgreSQL (pgvector).
3. Retrieval: embed the customer's message and find the closest chunks.
"""

import logging
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models import Document, DocumentChunk
from services import embedding_service


KNOWLEDGE_BASE_DIR = Path(__file__).resolve().parent.parent / "knowledge_base"

logger = logging.getLogger(__name__)

SOURCE_LABEL = "Fictional sample policy"

# Chunk size limits, in characters
MIN_CHUNK_CHARS = 200
MAX_CHUNK_CHARS = 1200

# Retrieval settings
TOP_K = 3

# Cosine distance: 0 = same meaning, larger = less related.
# Chunks further away than this are ignored. Chosen from real
# measurements with BAAI/bge-small-en-v1.5 on the sample documents:
# related questions had a best match of 0.10-0.30, unrelated ones
# (bugs, outages, small talk) 0.38 or more. See tests/test_rag.py.
MAX_DISTANCE = 0.33


# ---------------------------------------------------------------
# 1. Chunking
# ---------------------------------------------------------------

def parse_document(text: str) -> tuple[str, list[tuple[str, str]]]:
    """
    Return (title, sections) for a Markdown document.

    title    = the "# " heading
    sections = [(section heading, section text), ...] from "## " headings

    Blockquote lines (the fictional-sample banner) are not used as
    policy content; the label is attached to every source instead.
    """

    title = ""
    sections = []
    heading = None
    lines = []

    for line in text.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif line.startswith("## "):
            if heading is not None:
                sections.append((heading, "\n".join(lines).strip()))
            heading = line[3:].strip()
            lines = []
        elif line.startswith(">"):
            continue
        elif heading is not None:
            lines.append(line)

    if heading is not None:
        sections.append((heading, "\n".join(lines).strip()))

    if not title:
        raise ValueError("Document has no '# ' title.")

    return title, [(h, body) for h, body in sections if body]


def split_long_text(text: str, max_chars: int) -> list[str]:
    """Split text at paragraph breaks into pieces of at most max_chars."""

    pieces = []
    current = ""

    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()

        if current and len(current) + len(paragraph) + 2 > max_chars:
            pieces.append(current)
            current = paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph

    if current:
        pieces.append(current)

    return pieces


def chunk_document(text: str) -> tuple[str, list[str]]:
    """
    Split a document into chunks of roughly one section each.

    Every chunk starts with "<title> - <section>" so it still makes
    sense on its own. Short sections are merged with the next one;
    long sections are split at paragraph breaks.
    """

    title, sections = parse_document(text)

    # Merge sections that are too short
    merged = []
    for heading, body in sections:
        if merged and len(merged[-1][1]) < MIN_CHUNK_CHARS:
            previous_heading, previous_body = merged[-1]
            merged[-1] = (f"{previous_heading} / {heading}",
                          f"{previous_body}\n\n{body}")
        else:
            merged.append((heading, body))

    chunks = []
    for heading, body in merged:
        for piece in split_long_text(body, MAX_CHUNK_CHARS):
            chunk = f"{title} - {heading}\n\n{piece}"
            if chunk not in chunks:
                chunks.append(chunk)

    return title, chunks


# ---------------------------------------------------------------
# 2. Ingestion
# ---------------------------------------------------------------

def ingest_documents(session: Session, directory: Path = KNOWLEDGE_BASE_DIR,
                     embed=embedding_service.embed_documents) -> dict:
    """
    Store every .md document in `directory` with its chunks and embeddings.

    Safe to run repeatedly:
    - an unchanged document is skipped (no duplicates)
    - a changed document gets ONLY its own chunks replaced
    - documents that are not in the folder are never touched

    All changes are saved in one transaction. Embeddings are created
    before anything is changed, so a failure leaves the database as it was.
    """

    summary = {"added": [], "updated": [], "unchanged": []}

    try:
        for path in sorted(Path(directory).glob("*.md")):
            title, chunks = chunk_document(path.read_text(encoding="utf-8"))

            document = session.scalar(
                select(Document).where(Document.filename == path.name)
            )

            if (document is not None and document.title == title
                    and [c.content for c in document.chunks] == chunks):
                summary["unchanged"].append(path.name)
                continue

            embeddings = embed(chunks)

            if document is None:
                document = Document(title=title, filename=path.name)
                session.add(document)
                summary["added"].append(path.name)
            else:
                document.title = title
                # delete-orphan removes this document's old chunks only
                document.chunks.clear()
                session.flush()
                summary["updated"].append(path.name)

            for content, embedding in zip(chunks, embeddings):
                document.chunks.append(
                    DocumentChunk(content=content, embedding=embedding)
                )

            session.flush()

        session.commit()

    except Exception:
        session.rollback()
        raise

    return summary


# ---------------------------------------------------------------
# 3. Retrieval
# ---------------------------------------------------------------

def retrieve_chunks(session: Session, query: str, top_k: int = TOP_K,
                    max_distance: float = MAX_DISTANCE,
                    embed=embedding_service.embed_query) -> list[dict]:
    """
    Return up to top_k chunks whose cosine distance to the query is at
    most max_distance, closest first.
    """

    query_embedding = embed(query)
    distance = DocumentChunk.embedding.cosine_distance(query_embedding)

    rows = session.execute(
        select(DocumentChunk.content, Document.title, Document.filename,
               distance.label("distance"))
        .join(DocumentChunk.document)
        .where(distance <= max_distance)
        .order_by(distance, DocumentChunk.id)
        .limit(top_k)
    ).all()

    return [
        {
            "content": row.content,
            "title": row.title,
            "filename": row.filename,
            "distance": round(float(row.distance), 4),
        }
        for row in rows
    ]


def sources_from_chunks(chunks: list[dict]) -> list[dict]:
    """One entry per document (no duplicates), in retrieval order."""

    sources = []
    seen = set()

    for chunk in chunks:
        if chunk["filename"] not in seen:
            seen.add(chunk["filename"])
            sources.append({
                "title": chunk["title"],
                "filename": chunk["filename"],
                "label": SOURCE_LABEL,
            })

    return sources


def find_policy_context(session: Session, query: str,
                        embed=embedding_service.embed_query):
    """
    Retrieval for the /triage endpoint.

    Returns (chunks, status):
    - status "found":              relevant chunks were retrieved
    - status "no_relevant_policy": nothing was close enough
    - status "unavailable":        the model or database failed; the AI
                                   is then told no policy text is available
    """

    try:
        chunks = retrieve_chunks(session, query, embed=embed)

    except (embedding_service.EmbeddingUnavailableError,
            SQLAlchemyError) as error:
        logger.warning("Policy retrieval unavailable: %s",
                       type(error).__name__)

        try:
            session.rollback()
        except SQLAlchemyError:
            pass

        return [], "unavailable"

    return chunks, ("found" if chunks else "no_relevant_policy")
