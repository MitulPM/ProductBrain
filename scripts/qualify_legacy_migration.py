"""Developer-only, pinned historical source replay. Never accepts a workspace path."""
import argparse
from contextlib import closing
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from unittest.mock import patch


V1 = "20e337014068f113696ab7869a8c518b7eeeb830"
V2 = "605df55b43b7c52028cabe263fe224f84feb0c26"
LAB = "ea70b8ada5a51fb00d5ddb5ba9747ec7d75bf401"
PASSAGE = "Existing guests stay read-only.\r\nPaid editors can edit.\r\n"


def command(folder, *argv, timeout=30):
    # Pin subprocess imports and all writable user state to this disposable rehearsal.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(HOME=str(folder), XDG_CONFIG_HOME=str(folder), XDG_DATA_HOME=str(folder),
               XDG_CACHE_HOME=str(folder), PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
               PB_REHEARSAL_TMP=str(folder.parent.parent.resolve()))
    return subprocess.run(argv, cwd=folder, env=env, check=True, timeout=timeout,
                          text=True, stdout=subprocess.PIPE).stdout


def source_tree(repo, rev, destination):
    destination.mkdir(mode=0o700)
    archive = subprocess.check_output(
        ["git", "-C", str(repo), "archive", "--format=tar", rev, "productbrain", "scripts", "data", "tests", "contracts"],
        timeout=30,
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        members = files.getmembers()
        if not all(m.isreg() or m.isdir() for m in members):
            raise ValueError("Unexpected non-file in pinned release source.")
        files.extractall(destination, members=members, filter="data")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Snapshot integrity failed.")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Snapshot references are inconsistent.")


def open_ro(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)


def snapshot(source, target, *, available=None):
    """Copy coherently with SQLite, never overwrite; keep headroom for all copies."""
    with closing(open_ro(source)) as origin:
        origin.execute("PRAGMA trusted_schema=OFF")
        origin.execute("BEGIN")
        check(origin)
        size = origin.execute("PRAGMA page_count").fetchone()[0] * origin.execute("PRAGMA page_size").fetchone()[0]
        available = shutil.disk_usage(target.parent).free if available is None else available
        if available < 16 * 1024 * 1024 + 4 * size:
            raise ValueError("Insufficient space for backup, candidate and rollback.")
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(target, timeout=2)) as backup:
                origin.backup(backup)
                check(backup)
        except BaseException:
            target.unlink()
            raise


def wal_snapshot_fixture(root):
    source, target = root / "wal.sqlite3", root / "wal-backup.sqlite3"
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE receipt (id TEXT PRIMARY KEY)")
        writer.execute("INSERT INTO receipt VALUES ('committed')")
        writer.commit()
        writer.execute("INSERT INTO receipt VALUES ('uncommitted')")
        before = {p.name: digest(p) for p in (source, source.with_suffix(".sqlite3-wal"))}
        snapshot(source, target)
        with closing(open_ro(target)) as copied:
            assert copied.execute("SELECT id FROM receipt").fetchall() == [("committed",)]
        verify_digests(root, before)
        writer.rollback()


def verify_digests(root, expected):
    if any(digest(root / name) != checksum for name, checksum in expected.items()):
        raise ValueError("Backup checksum mismatch. Use a separate verified recovery copy.")


def child(version, experiment):
    sys.path.insert(0, str(Path.cwd()))  # subprocess cwd is the pinned extracted release.
    from productbrain import migrations
    from productbrain.store import Store
    from productbrain.proposals import jobs, review
    from scripts.prepare_agent_demo import prepare

    path = Path("origin.sqlite3")
    if experiment == "seed":
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        store = Store(path)
        store.ingest([dict(id="pm-guest", title="Guest safeguards", kind="decision", synthetic=True,
                           date="2026-03-02", text=PASSAGE, entities={}, edges=[], state="accepted")])
        v = store.history()[0]["version_id"]
        assert store.source(v)["text"] == PASSAGE
        assert review(store, prepare(Path("data/agent-demo").resolve()))["status"] == "ok"
        assert jobs(store)
        if version == "v1":
            assert migrations.migrate(path, Path("v1-before.sqlite3"))["applied"] == [1]
        print(v)
        return

    from productbrain import projection
    origin = Store(Path("legacy.sqlite3"))
    good = Path("verified-backup.sqlite3")
    candidate = Path("candidate.sqlite3")
    backup = Path("apply-backup.sqlite3")
    before = digest(Path("legacy.sqlite3"))
    try:
        snapshot(Path("legacy.sqlite3"), good, available=0)
    except ValueError as e:
        assert "Insufficient space" in str(e) and not good.exists()
    else:
        raise AssertionError("Low-space preflight allowed a backup.")
    snapshot(Path("legacy.sqlite3"), good)
    expected = {good.name: digest(good)}
    verify_digests(Path.cwd(), expected)
    snapshot(good, candidate)
    history, receipts = origin.history(), jobs(origin)
    v = history[0]["version_id"]
    applied = [2, 3] if version == "from-v1" else [1, 2, 3]

    def fail_after_backup(src, dst):
        real_copy(src, dst)
        raise InterruptedError("after verified migration backup")

    def fail_in_backfill(db):
        real_backfill(db)
        raise InterruptedError("after projection backfill")

    real_copy, real_backfill = migrations._copy, projection.backfill
    for stage, replacement, module in (
        ("_copy", fail_after_backup, migrations),
        ("backfill", fail_in_backfill, projection),
    ):
        initial = digest(candidate)
        with patch.object(module, stage, replacement):
            try:
                migrations.migrate(candidate, backup)
            except InterruptedError:
                assert digest(candidate) == initial and backup.exists()
                with closing(open_ro(backup)) as db:
                    check(db)
            else:
                raise AssertionError("Interrupted migration did not stop.")
        backup.rename(Path(stage + "-held.sqlite3"))

    assert migrations.migrate(candidate, backup)["applied"] == applied
    assert migrations.migrate(candidate, backup)["applied"] == []
    migrated = Store(candidate)
    assert migrated.history() == history and jobs(migrated) == receipts
    assert migrated.source(v)["text"].encode() == PASSAGE.encode()
    with closing(open_ro(candidate)) as db:
        check(db)
        recorded = dict(db.execute("SELECT version, checksum FROM schema_migrations"))
        assert recorded == {number: sha256(sql.encode()).hexdigest()
                            for number, sql in migrations.MIGRATIONS.items()}
    restored = Path("restored.sqlite3")
    damaged = Path("tampered.sqlite3")
    snapshot(good, damaged)
    damaged.write_bytes(b"not a valid backup")
    try:
        verify_digests(Path.cwd(), {damaged.name: expected[good.name]})
    except ValueError:
        assert not restored.exists()
    else:
        raise AssertionError("Tampered backup was eligible to restore.")
    verify_digests(Path.cwd(), expected)
    migrations.restore(good, restored)
    assert Store(restored).history() == history and jobs(Store(restored)) == receipts
    assert digest(Path("legacy.sqlite3")) == before
    print(json.dumps(dict(applied=applied, source_unchanged=True, interrupted=2,
                          receipt_exact=True, citation=v + "#text", checksums=recorded)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_repo", type=Path, help="Local Git object repository with both pinned releases")
    parser.add_argument("--lab-repo", type=Path, help="Local Git object repository with pinned Lab checkpoint")
    args = parser.parse_args()
    script = str(Path(__file__).resolve())
    with TemporaryDirectory(prefix="pb-migration-rehearsal-") as directory:
        root = Path(directory)
        wal_snapshot_fixture(root)
        v1, v2 = root / "v1", root / "v2"
        source_tree(args.release_repo, V1, v1)
        source_tree(args.release_repo, V2, v2)
        for src in (v1, v2):
            command(src, sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_migrations.py")
        command(v2, sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_review_v2.py")
        for source, tag, shape in ((v1, "v1", "from-v1"), (v2, "v2", "unmigrated-v2")):
            version = command(source, sys.executable, script, "--private-fixture", tag, "seed").strip()
            snapshot(source / "origin.sqlite3", v2 / "legacy.sqlite3")
            outcome = command(v2, sys.executable, script, "--private-fixture", shape, "upgrade")
            if tag == "v1":
                previous = command(v1, sys.executable, "-m", "productbrain", "--db",
                                   str(v2 / "restored.sqlite3"), "source", version)
                assert json.loads(previous)["text"] == PASSAGE
            print(shape, outcome.strip())
            for name in ("legacy", "verified-backup", "candidate", "apply-backup", "restored", "tampered",
                         "_copy-held", "backfill-held"):
                (v2 / (name + ".sqlite3")).unlink()
        if args.lab_repo:
            lab = root / "lab"
            source_tree(args.lab_repo, LAB, lab)
            command(lab, sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_legacy_snapshot.py")
            print("Pinned Lab snapshot fixtures passed; browser not exercised.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Rehearsal requires enabled assertions.")
    if len(sys.argv) == 4 and sys.argv[1] == "--private-fixture":
        # Authenticate the internally extracted cwd by the complete pinned runner before
        # invoking this helper; it offers no user path, installed route, or app privilege.
        # Child artifacts are created exclusively in the rehearsal's owner-private directory.
        cwd = Path.cwd()
        if (not os.environ.get("PB_REHEARSAL_TMP")
                or cwd.parent.parent.resolve() != Path(os.environ["PB_REHEARSAL_TMP"]).resolve()
                or not cwd.parent.name.startswith("pb-migration-rehearsal-")
                or cwd.parent.stat().st_mode & 0o077
                or cwd.name not in {"v1", "v2"}
                or os.environ.get("HOME") != str(cwd)):
            raise SystemExit("This helper is only for private rehearsal fixtures.")
        child(sys.argv[2], sys.argv[3])
    else:
        main()
