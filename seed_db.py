"""
Add the support categories and teams to the database.

Usage (from the project root, after running init_db.py):
    python seed_db.py --target test     # uses TEST_DATABASE_URL
    python seed_db.py --target dev      # uses DATABASE_URL

The names come from TEAM_MAPPING in tools/support_tools.py, which is
the single source of truth. This script does not keep its own copy.

It is safe to run more than once: a category or team is only added
if no row with that name exists yet. Existing rows are never changed
or deleted.
"""

import argparse
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from init_db import choose_database_url
from models import SupportCategory, SupportTeam
from tools import support_tools


def add_if_missing(session: Session, model, name: str) -> bool:
    """Add a row with this name unless one already exists."""

    existing = session.scalar(select(model).where(model.name == name))

    if existing is not None:
        return False

    session.add(model(name=name))
    return True


def seed_categories_and_teams(session: Session) -> dict:
    """
    Insert every category and team from TEAM_MAPPING that is missing.

    Saves everything in one transaction: either all missing rows are
    added, or (if an error happens) none are.

    Returns how many categories and teams were added.
    """

    categories_added = 0
    teams_added = 0

    try:
        for category, team in support_tools.TEAM_MAPPING.items():
            if add_if_missing(session, SupportCategory, category):
                categories_added += 1

            if add_if_missing(session, SupportTeam, team):
                teams_added += 1

            # Send the new rows to the database now, so the next
            # check sees them (two categories could share one team).
            session.flush()

        session.commit()

    except SQLAlchemyError:
        session.rollback()
        raise

    return {"categories_added": categories_added, "teams_added": teams_added}


def main():
    parser = argparse.ArgumentParser(
        description="Add the support categories and teams (no deletes)."
    )
    parser.add_argument(
        "--target",
        choices=["dev", "test"],
        required=True,
        help="Which database to seed.",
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

    engine = create_engine(url, pool_pre_ping=True)

    try:
        with Session(engine) as session:
            result = seed_categories_and_teams(session)

    except SQLAlchemyError as error:
        print("ERROR: Could not seed the database. "
              "Check that PostgreSQL is running and that "
              "init_db.py has been run for this target.")
        details = getattr(error, "orig", None) or error
        print(f"Details  : {type(error).__name__}: {details}")
        sys.exit(1)

    finally:
        engine.dispose()

    print(f"Added    : {result['categories_added']} categories, "
          f"{result['teams_added']} teams")
    print(f"Total    : {len(support_tools.TEAM_MAPPING)} categories "
          "in tools/support_tools.py")
    print("Seeding finished successfully.")


if __name__ == "__main__":
    main()
