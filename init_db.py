"""
Create the database tables for the Intelligent Support Triage Agent.

Usage (from the project root):
    python init_db.py --target test     # uses TEST_DATABASE_URL
    python init_db.py --target dev      # uses DATABASE_URL

What it does:
1. Enables the pgvector extension (needed for the embedding column).
2. Creates any tables from models.py that do not exist yet.
3. Checks that all expected tables exist and that the embedding
   column is vector(384).

It is safe to run more than once: create_all() only creates missing
tables. It never deletes tables or data, and it does not change
tables that already exist. It does not add any data.
"""

import argparse
import os
import sys

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

from db_url import normalize_database_url


EXPECTED_TABLES = {
    "users",
    "support_categories",
    "support_teams",
    "conversations",
    "messages",
    "tickets",
    "ticket_details",
    "documents",
    "document_chunks",
}


def choose_database_url(target: str) -> str:
    """
    Return the database URL for the chosen target.

    Safety rules for the test target, so tests can never run
    against the development database by mistake:
    - TEST_DATABASE_URL must be set
    - it must be different from DATABASE_URL
    - its database name must end with "_test"
    """

    dev_url = os.getenv("DATABASE_URL")
    test_url = os.getenv("TEST_DATABASE_URL")

    # postgres:// and postgresql:// URLs (hosting platforms) use psycopg 3
    dev_url = normalize_database_url(dev_url) if dev_url else dev_url
    test_url = normalize_database_url(test_url) if test_url else test_url

    if target == "dev":
        if not dev_url:
            raise RuntimeError("DATABASE_URL is missing from the environment.")
        return dev_url

    if not test_url:
        raise RuntimeError("TEST_DATABASE_URL is missing from the environment.")

    if dev_url and make_url(test_url) == make_url(dev_url):
        raise RuntimeError(
            "TEST_DATABASE_URL must not be the same as DATABASE_URL."
        )

    database_name = make_url(test_url).database or ""

    if not database_name.endswith("_test"):
        raise RuntimeError(
            "The test database name must end with '_test' "
            f"(got '{database_name}')."
        )

    return test_url


def verify_schema(engine) -> list:
    """Return a list of problems with the schema (empty if it is correct)."""

    from sqlalchemy import inspect, text

    problems = []

    existing_tables = set(inspect(engine).get_table_names())
    missing = EXPECTED_TABLES - existing_tables

    if missing:
        problems.append(f"Missing tables: {sorted(missing)}")

    if "document_chunks" in existing_tables:
        with engine.connect() as connection:
            embedding_type = connection.execute(text(
                "SELECT format_type(atttypid, atttypmod) "
                "FROM pg_attribute "
                "WHERE attrelid = 'document_chunks'::regclass "
                "AND attname = 'embedding'"
            )).scalar()

        if embedding_type != "vector(384)":
            problems.append(
                f"document_chunks.embedding is {embedding_type}, "
                "expected vector(384)"
            )

    return problems


def main():
    parser = argparse.ArgumentParser(
        description="Create the database tables (no data is added)."
    )
    parser.add_argument(
        "--target",
        choices=["dev", "test"],
        required=True,
        help="Which database to initialise.",
    )
    args = parser.parse_args()

    load_dotenv()

    try:
        url = choose_database_url(args.target)
    except RuntimeError as error:
        print(f"ERROR: {error}")
        sys.exit(1)

    # database.py reads DATABASE_URL when it is imported, so point it
    # at the chosen database first. load_dotenv() does not overwrite a
    # variable that is already set.
    os.environ["DATABASE_URL"] = url

    from sqlalchemy import text

    import models  # noqa: F401  (registers the tables on Base)
    from database import Base, engine

    print(f"Target   : {args.target}")
    print(f"Database : {engine.url.render_as_string(hide_password=True)}")

    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))

        Base.metadata.create_all(engine)
        problems = verify_schema(engine)

    except Exception as error:
        print(f"ERROR: Could not initialise the database: {error}")
        sys.exit(1)

    finally:
        engine.dispose()

    if problems:
        for problem in problems:
            print(f"ERROR: {problem}")
        sys.exit(1)

    print(f"Tables   : {', '.join(sorted(EXPECTED_TABLES))}")
    print("Embedding: document_chunks.embedding is vector(384)")
    print("Database initialised successfully.")


if __name__ == "__main__":
    main()
