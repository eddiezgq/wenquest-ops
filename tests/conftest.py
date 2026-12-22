"""Shared fixtures. Database tests need PostgreSQL: set WQO_TEST_DB (CI always does)."""

import os

import pytest

from wqops.hub import db as DB


@pytest.fixture
def db_url():
    url = os.environ.get("WQO_TEST_DB")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("WQO_TEST_DB must be set in CI")
        pytest.skip("set WQO_TEST_DB to run database tests")
    with DB.connect(url) as c:
        c.execute("drop schema public cascade")
        c.execute("create schema public")
    return url


@pytest.fixture(scope="session")
def _template():
    """A database with every migration applied, made once: tests copy it instead of applying them all each time."""
    url = os.environ.get("WQO_TEST_DB")
    if not url:
        return None
    base, name = url.rsplit("/", 1)
    tpl = f"{name}_template"
    with DB.connect(f"{base}/postgres") as c:
        c.execute(f'drop database if exists "{tpl}" with (force)')
        c.execute(f'create database "{tpl}"')
    with DB.connect(f"{base}/{tpl}") as c:
        DB.migrate(c)
    return base, name, tpl


@pytest.fixture
def conn(db_url, _template):
    base, name, tpl = _template
    with DB.connect(f"{base}/postgres") as c:
        c.execute(f'drop database "{name}" with (force)')
        c.execute(f'create database "{name}" template "{tpl}"')
    c = DB.connect(db_url)
    yield c
    c.close()
