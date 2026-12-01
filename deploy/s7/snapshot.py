"""Stream or restore the local Agent volumes while the application is stopped."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tarfile
import tempfile


STATE = Path("/data/conversations")
CHROMA = Path("/data/chroma")
DATABASE = "checkpoints.sqlite"


def verify_sqlite(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    db.execute("SELECT 1 FROM app_sessions LIMIT 1").fetchall()


def backup(staging):
    target = staging / DATABASE
    with closing(sqlite3.connect(f"file:{STATE / DATABASE}?mode=ro", uri=True, autocommit=True)) as source:
        with closing(sqlite3.connect(target, autocommit=True)) as destination:
            source.backup(destination)
            destination.execute("PRAGMA journal_mode=DELETE")
            verify_sqlite(destination)
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as archive:
        archive.add(target, arcname=DATABASE)
        archive.add(CHROMA, arcname="chroma")


def restore(staging):
    if any(STATE.iterdir()) or any(CHROMA.iterdir()):
        raise ValueError("Agent restore requires empty volumes")
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as archive:
        for member in archive:
            path = Path(member.name)
            if not path.parts or path.parts[0] not in (DATABASE, "chroma") or ".." in path.parts:
                raise ValueError("Unexpected Agent snapshot path")
            if not member.isfile() and not member.isdir():
                raise ValueError("Agent snapshots allow only local directories and files")
            archive.extract(member, staging, filter="data")
    target = staging / DATABASE
    if not target.is_file() or not (staging / "chroma").is_dir():
        raise ValueError("Incomplete Agent snapshot")
    with closing(sqlite3.connect(f"file:{target}?mode=ro", uri=True, autocommit=True)) as db:
        verify_sqlite(db)
    shutil.copyfile(target, STATE / DATABASE)
    shutil.copytree(staging / "chroma", CHROMA, dirs_exist_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore"))
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="agent-snapshot-") as temporary:
        action = backup if args.action == "backup" else restore
        action(Path(temporary))


if __name__ == "__main__":
    main()
