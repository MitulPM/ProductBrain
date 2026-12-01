"""Local developer and reviewer workflows."""

import argparse
import json
import sqlite3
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
    commands.add_parser("migrate").add_argument("--backup", required=True)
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
    server = commands.add_parser("serve")
    server.add_argument("--port", type=int, default=8000)
    server.add_argument("--legacy", action="store_true", help="Serve the native compatibility workbench")
    args = parser.parse_args()
    try:
        if args.command == "migrate":
            from .migrations import migrate

            result = migrate(args.db, args.backup)
        elif args.command == "answer":
            from .answers import answer

            result = answer(Store(args.db), {"question": args.question, "mode": "answer",
                           "consent": args.send_evidence, "fallback": not args.no_fallback})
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
                connection.execute("DELETE FROM versions")
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='graph_proposal_jobs'"
                ).fetchone():
                    connection.execute("DELETE FROM graph_proposal_jobs")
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
        else:
            store = Store(args.db)
            if args.command == "serve":
                from .web import serve

                serve(store, args.port, legacy=args.legacy)
                return 0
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
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"ProductBrain: {error}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(isinstance(result, dict) and result.get("status") in {"error", "partial"})


if __name__ == "__main__":
    raise SystemExit(main())
