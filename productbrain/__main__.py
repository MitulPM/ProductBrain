"""Local developer and reviewer workflows."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .store import Store

DATA = Path(__file__).resolve().parent / "fixtures"
if not DATA.is_dir():
    DATA = Path(__file__).resolve().parent.parent / "data"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description="ProductBrain evidence workspace")
    parser.add_argument("--version", action="version", version=f"ProductBrain {__version__}")
    parser.add_argument("--db", default="productbrain.sqlite3")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("seed", "update", "reset", "timeline", "evaluate", "demo"):
        commands.add_parser(name)
    commands.add_parser("import").add_argument("path")
    commands.add_parser("source").add_argument("version")
    commands.add_parser("source-plan", help="Compare a local snapshot without writing knowledge").add_argument("request")
    commands.add_parser("migrate").add_argument("--backup", required=True)
    commands.add_parser("legacy-dry-run", help="Inventory a closed legacy backup without changing it").add_argument("snapshot")
    convert = commands.add_parser("legacy-draft", help="Export explicitly selected legacy decisions as a separate draft")
    convert.add_argument("snapshot")
    convert.add_argument("--source-sha256", required=True)
    convert.add_argument("--version-id", required=True, action="append")
    convert.add_argument("--out", required=True)
    generated = commands.add_parser("answer")
    generated.add_argument("question")
    generated.add_argument("--send-evidence", action="store_true")
    generated.add_argument("--no-fallback", action="store_true")
    for name in ("ask", "context"):
        query = commands.add_parser(name)
        query.add_argument("question")
        query.add_argument("--as-of")
        query.add_argument("--recorded-as-of")
        query.add_argument("--mode", choices=("keyword", "vector", "graph", "temporal_graph", "semantic"), default="temporal_graph")
    graph = commands.add_parser("graph").add_subparsers(dest="action", required=True)
    for action in ("validate", "preview", "apply"):
        command = graph.add_parser(action)
        command.add_argument("proposal")
        if action == "apply":
            approval = command.add_mutually_exclusive_group(required=True)
            approval.add_argument("--approve-all", action="store_true")
            approval.add_argument("--accept", nargs="+")
            approval.add_argument("--dry-run", action="store_true")
    v2 = graph.add_parser("review-v2", help="Interactively preview and approve an exact v2 proposal")
    v2.add_argument("proposal")
    v2.add_argument("--create-product", action="store_true")
    identity = graph.add_parser("review-identity", help="Review one exact identity action at a terminal")
    identity.add_argument("proposal")
    identity_receipt = graph.add_parser("receipt-identity", help="Recover an exact identity action receipt")
    identity_receipt.add_argument("proposal")
    receipt = graph.add_parser("receipt-v2", help="Recover an exact committed v2 receipt")
    receipt.add_argument("proposal")
    receipt.add_argument("--accept", nargs="+", required=True)
    receipt.add_argument("--reject", nargs="*", default=[])
    server = commands.add_parser("serve")
    server.add_argument("--port", type=int, default=8000)
    launch = server.add_mutually_exclusive_group()
    launch.add_argument("--legacy", action="store_true", help="Serve the native compatibility workbench")
    launch.add_argument("--workbench", action="store_true", help="Serve the previous React evidence workbench")
    args = parser.parse_args()
    try:
        if args.command == "legacy-dry-run":
            from .legacy_snapshot import inventory_snapshot
            result = inventory_snapshot(args.snapshot)
        elif args.command == "legacy-draft":
            from .legacy_snapshot import export_legacy_draft
            result = export_legacy_draft(args.snapshot, args.source_sha256, args.version_id, args.out)
        elif args.command == "migrate":
            from .migrations import migrate

            result = migrate(args.db, args.backup)
        elif args.command == "source-plan":
            from .proposal_v2 import _reject_constant, _strict_object
            from .source_plan import plan

            with Path(args.request).open("rb") as file:
                raw = file.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("Planning request exceeds 2 MB")
            try:
                request = json.loads(raw.decode("utf-8"), object_pairs_hook=_strict_object,
                                     parse_constant=_reject_constant)
            except RecursionError:
                raise ValueError("Planning request is nested too deeply") from None
            result = plan(args.db, request)
        elif args.command == "answer":
            from .answers import answer

            result = answer(Store(args.db), {"question": args.question, "mode": "answer",
                           "consent": args.send_evidence, "fallback": not args.no_fallback})
        elif args.command == "graph" and args.action in ("review-identity", "receipt-identity"):
            from .identity_review import IdentityReviewSession

            if args.action == "review-identity" and not sys.stdin.isatty():
                raise ValueError("Identity review requires an interactive terminal")
            path = Path(args.proposal)
            with path.open("rb") as file:
                raw = file.read(8193)
            session = IdentityReviewSession(args.db)
            if args.action == "receipt-identity":
                result = session.receipt(raw)
            else:
                preview = session.preview(raw)
                print(json.dumps({"workspace_path": str(session.path), **preview}, indent=2))
                try:
                    approved = input("Type APPLY to authorize this exact identity action: ") == "APPLY"
                except (EOFError, KeyboardInterrupt):
                    approved = False
                if not approved:
                    parser.exit(1, "ProductBrain: Review cancelled. No identity decision was applied.\n")
                with path.open("rb") as file:
                    approved_bytes = file.read(8193)
                result = session.apply(approved_bytes, preview["preview_id"], confirmed=True)
        elif args.command == "graph" and args.action in ("review-v2", "receipt-v2"):
            from .proposal_contract import MAX_BYTES
            from .review_v2 import ReviewSession

            if args.action == "review-v2" and not sys.stdin.isatty():
                raise ValueError("V2 review requires an interactive terminal")
            with Path(args.proposal).open("rb") as file:
                raw = file.read(MAX_BYTES + 1)
            session = ReviewSession(args.db)
            if args.action == "receipt-v2":
                result = session.receipt(raw, args.accept, args.reject)
            else:
                preview = session.preview(raw, create_product=args.create_product)
                print(json.dumps({"workspace_path": str(session.path), **preview}, indent=2))
                try:
                    accepted = input("Accepted item IDs (space separated): ").split()
                    rejected = input("Rejected item IDs (space separated, optional): ").split()
                    confirmation = input("Type APPLY to authorize exactly those selections: ")
                except (EOFError, KeyboardInterrupt):
                    parser.exit(1, "\nProductBrain: Review cancelled. No knowledge was applied.\n")
                if confirmation != "APPLY":
                    parser.exit(1, "ProductBrain: Review cancelled. No knowledge was applied.\n")
                with Path(args.proposal).open("rb") as file:
                    approved_bytes = file.read(MAX_BYTES + 1)
                result = session.apply(approved_bytes, preview["preview_id"], accepted, rejected,
                                       confirmed=confirmation == "APPLY")
        elif args.command == "graph":
            from .proposals import preview, review, validate

            proposal = load(args.proposal)
            if args.action == "validate":
                result = validate(proposal)
            elif args.action == "preview" or args.dry_run:
                result = preview(Store(args.db), proposal)
            else:
                result = review(Store(args.db), proposal, args.accept)
        elif args.command == "reset":
            # Initialize the schema first so reset also works on a clean checkout.
            Store(args.db)
            with sqlite3.connect(args.db) as connection:
                connection.execute("PRAGMA foreign_keys = ON")
                from .review_storage import reset_guard

                connection.execute("BEGIN IMMEDIATE")
                reset_guard(connection)
                connection.execute("DELETE FROM versions")
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='graph_proposal_jobs'"
                ).fetchone():
                    connection.execute("DELETE FROM graph_proposal_jobs")
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_projection'"
                ).fetchone():
                    connection.execute("DELETE FROM knowledge_identities")
                    connection.execute("DELETE FROM knowledge_sources")
            result = {"status": "reset"}
        elif args.command in {"evaluate", "demo"}:
            from tempfile import TemporaryDirectory

            from .evaluation import evaluate

            with TemporaryDirectory() as directory:
                result = evaluate(Store(Path(directory) / "evaluation.sqlite3"))
            if args.command == "demo":
                result = {
                    "synthetic": True,
                    "scenarios": [row for row in result["results"] if row["mode"] == "temporal_graph"],
                }
        elif args.command == "serve":
            from .web import DeferredCompatibilityStore, serve

            standalone = not (args.legacy or args.workbench)
            store = DeferredCompatibilityStore(args.db) if standalone else Store(args.db)
            serve(store, args.port, legacy=args.legacy, decision_lab=standalone)
            return 0
        else:
            store = Store(args.db)
            if args.command in {"seed", "update", "import"}:
                path = {"seed": DATA / "reference.json", "update": DATA / "update.json"}.get(args.command)
                result = store.ingest(load(path if path is not None else args.path))
            elif args.command == "source":
                result = store.source(args.version)
                if result is None:
                    raise ValueError("Source version was not found")
            elif args.command == "timeline":
                result = store.history()
            else:
                result = store.query(args.question, args.mode, args.as_of, args.recorded_as_of)
    except (EOFError, ValueError, OSError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"ProductBrain: {error}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.command == "legacy-dry-run":
        return int(result["status"] != "dry-run")
    return int(isinstance(result, dict) and result.get("status") in {"error", "partial"})


if __name__ == "__main__":
    raise SystemExit(main())
