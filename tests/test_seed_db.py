"""
Tests for seed_db.py.

Database safety:
- These tests connect ONLY to TEST_DATABASE_URL (checked with the same
  rules as init_db.py: different from DATABASE_URL, name ends in _test).
- Each test runs inside a transaction that is rolled back at the end,
  so nothing a test inserts is ever saved, and existing rows are never
  changed or deleted.

Run from the project root (after `python init_db.py --target test`):
    python -m unittest tests.test_seed_db -v
"""

import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from dotenv import load_dotenv
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tools import support_tools


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DATABASES_CONFIGURED = bool(
    os.getenv("TEST_DATABASE_URL") and os.getenv("DATABASE_URL")
)


@unittest.skipUnless(DATABASES_CONFIGURED,
                     "TEST_DATABASE_URL and DATABASE_URL are not both set")
class SeedDatabaseTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # Imported here so this file can be loaded without a database
        import database
        import init_db
        import seed_db
        from models import SupportCategory, SupportTeam

        cls.database = database
        cls.seed_db = seed_db
        cls.SupportCategory = SupportCategory
        cls.SupportTeam = SupportTeam

        # Raises if TEST_DATABASE_URL is unsafe (e.g. equals DATABASE_URL)
        test_url = init_db.choose_database_url("test")
        cls.engine = create_engine(test_url)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

        # The development engine from database.py must never have
        # opened a connection during these tests.
        dev_pool = cls.database.engine.pool
        assert dev_pool.checkedin() == 0 and dev_pool.checkedout() == 0, \
            "A test connected to the development database!"

    def setUp(self):
        self.connection = self.engine.connect()
        self.transaction = self.connection.begin()

        # session.commit() inside seed_db only releases a savepoint;
        # the outer transaction is rolled back in tearDown.
        self.session = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

    def tearDown(self):
        self.session.close()
        self.transaction.rollback()
        self.connection.close()

    # Helpers

    def names(self, model):
        return set(self.session.scalars(select(model.name)))

    def count(self, model, name):
        return self.session.scalar(
            select(func.count()).select_from(model).where(model.name == name)
        )

    # Tests

    def test_connected_to_test_database_only(self):
        database_name = self.connection.engine.url.database
        self.assertTrue(database_name.endswith("_test"))

    def test_all_four_categories_are_seeded(self):
        self.seed_db.seed_categories_and_teams(self.session)

        expected = {
            "Payment Issues",
            "Account & Login Issues",
            "Technical Issues",
            "Refund & Cancellation",
        }
        self.assertTrue(expected.issubset(self.names(self.SupportCategory)))

    def test_all_four_teams_are_seeded_and_match_the_mapping(self):
        self.seed_db.seed_categories_and_teams(self.session)

        expected_mapping = {
            "Payment Issues": "Payments Support",
            "Account & Login Issues": "Account Support",
            "Technical Issues": "Technical Support",
            "Refund & Cancellation": "Refunds Support",
        }
        self.assertEqual(support_tools.TEAM_MAPPING, expected_mapping)

        teams = self.names(self.SupportTeam)
        for category, team in expected_mapping.items():
            self.assertIn(category, self.names(self.SupportCategory))
            self.assertIn(team, teams)
            self.assertEqual(support_tools.get_support_team(category), team)

    def test_running_twice_creates_no_duplicates(self):
        self.seed_db.seed_categories_and_teams(self.session)
        second = self.seed_db.seed_categories_and_teams(self.session)

        self.assertEqual(second, {"categories_added": 0, "teams_added": 0})

        for category, team in support_tools.TEAM_MAPPING.items():
            self.assertEqual(self.count(self.SupportCategory, category), 1)
            self.assertEqual(self.count(self.SupportTeam, team), 1)

    def test_existing_records_are_kept_unchanged(self):
        # Rows that exist before seeding: one of the real teams and an
        # unrelated category that is not in TEAM_MAPPING. (The team may
        # already exist if this test database was seeded before.)
        existing_team = self.session.scalar(select(self.SupportTeam).where(
            self.SupportTeam.name == "Payments Support"))

        if existing_team is None:
            existing_team = self.SupportTeam(name="Payments Support")
            self.session.add(existing_team)

        self.session.add(self.SupportCategory(name="Unrelated Test Category"))
        self.session.flush()
        existing_team_id = existing_team.id

        self.seed_db.seed_categories_and_teams(self.session)

        # The existing team was not duplicated or replaced
        self.assertEqual(self.count(self.SupportTeam, "Payments Support"), 1)
        team = self.session.scalar(select(self.SupportTeam).where(
            self.SupportTeam.name == "Payments Support"))
        self.assertEqual(team.id, existing_team_id)

        # The unrelated row was not removed
        self.assertEqual(
            self.count(self.SupportCategory, "Unrelated Test Category"), 1)

    def test_seeding_reads_mapping_from_support_tools(self):
        fake_mapping = {
            "Seed Test Category A": "Seed Test Team",
            "Seed Test Category B": "Seed Test Team",
        }

        with patch.object(support_tools, "TEAM_MAPPING", fake_mapping):
            result = self.seed_db.seed_categories_and_teams(self.session)

        # Two categories, but they share one team, so only one team row
        self.assertEqual(result, {"categories_added": 2, "teams_added": 1})
        self.assertEqual(self.count(self.SupportCategory,
                                    "Seed Test Category A"), 1)
        self.assertEqual(self.count(self.SupportTeam, "Seed Test Team"), 1)


@unittest.skipUnless(DATABASES_CONFIGURED,
                     "TEST_DATABASE_URL and DATABASE_URL are not both set")
class SeedErrorHandlingTests(unittest.TestCase):
    """Uses a fake session, so no database is touched."""

    def test_database_error_rolls_back_and_is_raised(self):
        import seed_db

        session = MagicMock()
        session.scalar.return_value = None
        session.commit.side_effect = OperationalError("COMMIT", {}, Exception())

        with self.assertRaises(OperationalError):
            seed_db.seed_categories_and_teams(session)

        session.rollback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
