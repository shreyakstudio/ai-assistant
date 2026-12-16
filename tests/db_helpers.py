"""
Shared helpers for tests that use the TEST database.

Database safety (same rules as tests/test_seed_db.py):
- Tests connect ONLY to TEST_DATABASE_URL, checked with init_db's rules
  (different from DATABASE_URL, database name ends in _test).
- Each test runs inside a transaction that is rolled back at the end,
  so nothing is saved and existing rows are never changed or deleted.
- After each test class, we check that the development engine from
  database.py never opened a connection.
"""

import os
import re
import unittest
import zlib
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# ai_service.py needs a key at import time; tests never call Groq
os.environ.setdefault("GROQ_API_KEY", "test-key-not-real")

DATABASES_CONFIGURED = bool(
    os.getenv("TEST_DATABASE_URL") and os.getenv("DATABASE_URL")
)

requires_test_database = unittest.skipUnless(
    DATABASES_CONFIGURED,
    "TEST_DATABASE_URL and DATABASE_URL are not both set"
)


class TestDatabaseCase(unittest.TestCase):
    """Gives each test a session on the TEST database, rolled back after."""

    @classmethod
    def setUpClass(cls):
        import database
        import init_db

        cls.database = database
        cls.engine = create_engine(init_db.choose_database_url("test"))

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

        dev_pool = cls.database.engine.pool
        assert dev_pool.checkedin() == 0 and dev_pool.checkedout() == 0, \
            "A test connected to the development database!"

    def setUp(self):
        self.connection = self.engine.connect()
        self.transaction = self.connection.begin()

        # commit() inside the code under test only releases a savepoint
        self.session = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

    def tearDown(self):
        self.session.close()
        self.transaction.rollback()
        self.connection.close()


# ---------------------------------------------------------------
# A fake embedding model, so most tests need no model download
# ---------------------------------------------------------------

def fake_embedding(text: str) -> list[float]:
    """
    384 numbers where each word adds 1 to one position.

    Texts that share words get similar vectors, which is enough to test
    storage and retrieval logic. (The real model understands meaning;
    it is tested separately.)
    """

    vector = [0.0] * 384

    for word in re.findall(r"[a-z]+", text.lower()):
        vector[zlib.crc32(word.encode()) % 384] += 1.0

    if not any(vector):
        vector[0] = 1.0

    return vector


def fake_embed_documents(texts: list[str]) -> list[list[float]]:
    return [fake_embedding(text) for text in texts]
