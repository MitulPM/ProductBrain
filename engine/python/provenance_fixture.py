"""Marker-gated proof using real exact evidence reads and disposable lineage."""
from base64 import b64decode, b64encode
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .evidence_api import _private_file, action as evidence
    from .evidence_provenance import PassageKey, Provenance
else:
    from evidence_api import _private_file, action as evidence
    from evidence_provenance import PassageKey, Provenance


def exercise(workspace):
    product = "fixture-relay"
    def add(caption, text, prior=None):
        reply = evidence(workspace,"add_evidence",{"caption":caption,
             "bytes":b64encode(text).decode("ascii"),"replaces":prior})
        return PassageKey(reply["reference"],1,1)
    def quote(scope, key):
        if scope != product:
            return None
        reply = evidence(workspace,"read_evidence",{"reference":key.reference,
                         "start_line":key.first,"end_line":key.last})
        return b64decode(reply["passage"]["bytes"]) if reply["state"] == "passage" else None
    try:
        original = add("Study.md",b"Reports: 14\r\n")
        revised = add("Study.md",b"Reports: 12\r\n",original.reference)
        sales = add("Sales.md",b"Summary of the earlier study\n")
        duplicate = add("Snapshot.md",b"Copy of the sales summary\n")
        unknown = add("Personal note.md",b"Source not established\n")
        path = _private_file(Path(workspace),"origins-smoke-v1.sqlite3")
        with closing(sqlite3.connect(path,isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            entries = Provenance(db,quote)
            # Just this run's new exact versions are linked to a fresh fixture
            # assertion. They do not modify any previously cited record.
            claim = "claim-" + original.reference
            db.execute("BEGIN IMMEDIATE")
            with db:
                entries.add(product,original,origin="study-" + original.reference)
                entries.add(product,revised,relation="correction",parent=original)
                entries.add(product,sales,relation="derivation",parent=original)
                entries.add(product,duplicate,relation="derivation",parent=sales)
                entries.add(product,unknown)
                for key in (original,revised,sales,duplicate,unknown):
                    entries.link(product,key,claim)
            grouped = entries.summary(product,claim)
            separate = entries.summary(product,claim,enabled=False)
            return {"state":"origins_fixture",
                    "origin_count":grouped["known_origins"],"unknown":grouped["unknown_independence"],
                    "before":quote(product,original) == b"Reports: 14\r\n",
                    "after":quote(product,revised) == b"Reports: 12\r\n",
                    "reverse":entries.affected(product,revised) == {"assertions":[claim],"truncated":False}
                              and entries.affected("other",revised)["assertions"] == [],
                    "recovery":separate["known_origins"] is None and separate["quotes"] == grouped["quotes"]}
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        return {"state":"unavailable"}
