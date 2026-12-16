"""
Load the fictional sample policy documents into the database for RAG.

Usage (from the project root, after init_db.py and seed_db.py):
    python ingest_documents.py --target test   # uses TEST_DATABASE_URL
    python ingest_documents.py --target dev    # uses DATABASE_URL

For every Markdown file in knowledge_base/ this script splits the text
into chunks, creates a 384-number embedding for each chunk with
FastEmbed (BAAI/bge-small-en-v1.5, on the local CPU) and stores them in
the documents and document_chunks tables.

Safe to run repeatedly: unchanged documents are skipped, a changed
document has only its own chunks replaced, and other data is never
touched. The first run downloads the model (about 65 MB).
"""

import argparse
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from init_db import choose_database_url
from services import rag_service
from services.embedding_service import EmbeddingUnavailableError, MODEL_NAME


def main():
    parser = argparse.ArgumentParser(
        description="Embed and store the sample policy documents."
    )
    parser.add_argument(
        "--target",
        choices=["dev", "test"],
        required=True,
        help="Which database to load the documents into.",
    )
    args = parser.parse_args()

    load_dotenv()

    try:
        url = choose_database_url(args.target)
    except RuntimeError as error:
        print(f"ERROR: {error}")
        sys.exit(1)

    print(f"Target   : {args.target}")
    print(f"Database : {make_url(url).render_as_string(hide_password=True)}")
    print(f"Folder   : {rag_service.KNOWLEDGE_BASE_DIR.name}/")
    print(f"Model    : {MODEL_NAME}")

    engine = create_engine(url, pool_pre_ping=True)

    try:
        with Session(engine) as session:
            summary = rag_service.ingest_documents(session)

    except EmbeddingUnavailableError as error:
        print(f"ERROR: {error} Check your internet connection for the "
              "first download.")
        sys.exit(1)

    except SQLAlchemyError as error:
        print("ERROR: Could not store the documents. Check that PostgreSQL "
              "is running and that init_db.py has been run for this target.")
        details = getattr(error, "orig", None) or error
        print(f"Details  : {type(error).__name__}: {details}")
        sys.exit(1)

    except (OSError, ValueError) as error:
        print(f"ERROR: Could not read the documents: {error}")
        sys.exit(1)

    finally:
        engine.dispose()

    for label in ["added", "updated", "unchanged"]:
        names = ", ".join(summary[label]) or "none"
        print(f"{label.capitalize():9}: {names}")

    print("Ingestion finished successfully.")


if __name__ == "__main__":
    main()
