"""
Tests for init_db.py.

- The safety checks for choosing a database need no database.
- The table-creation test runs only when TEST_DATABASE_URL is set,
  and only ever against that test database.

Run from the project root:
    python -m unittest tests.test_init_db -v
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import load_dotenv

import init_db


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEV_URL = "postgresql+psycopg://localhost/support_triage"
TEST_URL = "postgresql+psycopg://localhost/support_triage_test"


class ChooseDatabaseUrlTests(unittest.TestCase):

    def choose(self, target, env):
        with patch.dict(os.environ, env, clear=True):
            return init_db.choose_database_url(target)

    def test_dev_uses_database_url(self):
        url = self.choose("dev", {"DATABASE_URL": DEV_URL,
                                  "TEST_DATABASE_URL": TEST_URL})
        self.assertEqual(url, DEV_URL)

    def test_test_uses_test_database_url(self):
        url = self.choose("test", {"DATABASE_URL": DEV_URL,
                                   "TEST_DATABASE_URL": TEST_URL})
        self.assertEqual(url, TEST_URL)

    def test_missing_dev_url_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.choose("dev", {})

    def test_missing_test_url_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.choose("test", {"DATABASE_URL": DEV_URL})

    def test_test_url_equal_to_dev_url_is_rejected(self):
        same = "postgresql+psycopg://localhost/support_triage_test"
        with self.assertRaises(RuntimeError):
            self.choose("test", {"DATABASE_URL": same,
                                 "TEST_DATABASE_URL": same})

    # Hosting platforms (Render) give postgres:// or postgresql:// URLs

    def test_hosting_urls_use_psycopg_3(self):
        for given in ("postgres://u:p@db.example.com:5432/support_triage",
                      "postgresql://u:p@db.example.com:5432/support_triage"):
            with self.subTest(given=given):
                url = self.choose("dev", {"DATABASE_URL": given})
                self.assertEqual(
                    url,
                    "postgresql+psycopg://u:p@db.example.com:5432/"
                    "support_triage")

    def test_url_with_a_driver_is_unchanged(self):
        self.assertEqual(self.choose("dev", {"DATABASE_URL": DEV_URL}),
                         DEV_URL)

    def test_same_database_in_two_url_styles_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.choose("test", {
                "DATABASE_URL": "postgres://localhost/support_triage_test",
                "TEST_DATABASE_URL":
                    "postgresql+psycopg://localhost/support_triage_test",
            })

    def test_normalize_database_url(self):
        from db_url import normalize_database_url

        self.assertEqual(normalize_database_url("postgres://h/d"),
                         "postgresql+psycopg://h/d")
        self.assertEqual(normalize_database_url("postgresql://h/d"),
                         "postgresql+psycopg://h/d")
        self.assertEqual(normalize_database_url("postgresql+psycopg://h/d"),
                         "postgresql+psycopg://h/d")
        self.assertEqual(normalize_database_url("sqlite:///x.db"),
                         "sqlite:///x.db")

    def test_test_database_name_must_end_with_test(self):
        with self.assertRaises(RuntimeError):
            self.choose("test", {"DATABASE_URL": DEV_URL,
                                 "TEST_DATABASE_URL": DEV_URL + "_copy"})


load_dotenv(PROJECT_ROOT / ".env")


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"),
                     "TEST_DATABASE_URL is not set")
class InitTestDatabaseTests(unittest.TestCase):
    """Creates the tables in the TEST database and checks them."""

    def run_init(self):
        return subprocess.run(
            [sys.executable, "init_db.py", "--target", "test"],
            cwd=PROJECT_ROOT, capture_output=True, text=True
        )

    def test_creates_all_tables_and_vector_column(self):
        result = self.run_init()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("support_triage_test", result.stdout)
        self.assertIn("Database initialised successfully.", result.stdout)

        from sqlalchemy import create_engine, inspect

        engine = create_engine(os.environ["TEST_DATABASE_URL"])
        try:
            tables = set(inspect(engine).get_table_names())
            self.assertTrue(init_db.EXPECTED_TABLES.issubset(tables))
            self.assertEqual(init_db.verify_schema(engine), [])
        finally:
            engine.dispose()

    def test_running_twice_is_safe(self):
        self.assertEqual(self.run_init().returncode, 0)
        self.assertEqual(self.run_init().returncode, 0)


if __name__ == "__main__":
    unittest.main()
