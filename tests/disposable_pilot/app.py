"""Fictional collaboration product used only in the disposable QA lab."""
import sqlite3
import sys

from policy import grants_billable_access


def run(path, action, argument):
    with sqlite3.connect(path) as db:
        if action == "initialize":
            db.executescript("""
              CREATE TABLE directory(account TEXT PRIMARY KEY, role TEXT NOT NULL);
              CREATE TABLE entitlements(account TEXT PRIMARY KEY);
              CREATE TABLE thread_comments(account TEXT NOT NULL, body TEXT NOT NULL);
            """)
            members = [(f"editor-{i}",) for i in range(10)]
            db.executemany("INSERT INTO directory VALUES (?, 'editor')", members)
            db.executemany("INSERT INTO entitlements VALUES (?)", members)
        elif action == "invite":
            db.execute("INSERT INTO directory VALUES (?, 'guest')", (argument,))
            if grants_billable_access("guest"):
                db.execute("INSERT INTO entitlements VALUES (?)", (argument,))
        elif action == "comment":
            account, body = argument.split(":", 1)
            row = db.execute("SELECT role FROM directory WHERE account=?", (account,)).fetchone()
            if not row or row[0] not in ("guest", "editor") or not body:
                raise ValueError("Comment requires invited access and text.")
            db.execute("INSERT INTO thread_comments VALUES (?,?)", (account, body))
        else:
            raise ValueError("Unknown disposable operation.")


if __name__ == "__main__":
    run(*sys.argv[1:])
