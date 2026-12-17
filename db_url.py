"""
Database URLs from hosting platforms.
"""


def normalize_database_url(url: str) -> str:
    """
    Use the installed psycopg 3 driver for a plain PostgreSQL URL.

    Hosting platforms (for example Render) give URLs that start with
    postgres:// or postgresql://, which SQLAlchemy would open with the
    psycopg2 driver (not installed). A URL that already names a driver,
    such as postgresql+psycopg://, is returned unchanged.
    """

    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]

    return url
