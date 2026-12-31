"""Local story indicators, scoped to the signed-in account."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def _connect():
    folder = Path.home() / ".instaloader_desktop"
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "story-state.sqlite3", timeout=10)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS stories (account TEXT, story_id TEXT, "
        "viewed INTEGER DEFAULT 0, downloaded INTEGER DEFAULT 0, PRIMARY KEY(account, story_id))"
    )
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def mark_stories(account, ids, field):
    if not account or field not in ("viewed", "downloaded"):
        return
    with _connect() as connection:
        for story_id in ids:
            story_id = str(story_id).split("_", 1)[0]
            if not story_id.isdigit():
                continue
            connection.execute(
                f"INSERT INTO stories(account, story_id, {field}) VALUES (?, ?, 1) "
                f"ON CONFLICT(account, story_id) DO UPDATE SET {field}=1",
                (account.casefold(), story_id),
            )


def story_flags(account):
    if not account:
        return set(), set()
    with _connect() as connection:
        rows = connection.execute(
            "SELECT story_id, viewed, downloaded FROM stories WHERE account=?", (account.casefold(),)
        ).fetchall()
    return ({row[0] for row in rows if row[1]}, {row[0] for row in rows if row[2]})


def story_ring(story_ids, seen, latest, viewed, downloaded):
    ids = {str(value).split("_", 1)[0] for value in story_ids}
    if ids & downloaded:
        return "downloaded"
    if (ids and ids <= viewed) or (seen and latest and int(seen) >= int(latest)):
        return "viewed"
    return "new"
