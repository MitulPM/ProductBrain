"""Owner-side grant controls; no agent can reach these through the read adapter."""
from contextlib import closing
from pathlib import Path
import sqlite3

if __package__:
    from .draft_store import DraftStore
    from .evidence_api import _private_file, action as evidence
    from .grant_reader import read as granted_read
    from .grant_store import Denied, GrantStore
else:
    from draft_store import DraftStore
    from evidence_api import _private_file, action as evidence
    from grant_reader import read as granted_read
    from grant_store import Denied, GrantStore

# This slice shares only the exact bytes and their citation. The adapter does
# not see other fields; add broader scopes only after their UI can show them.
READ_FIELDS = ("bytes", "reference")


class LocalAuthority:
    def __init__(self, workspace, incarnation, db, now=None):
        self._workspace = Path(workspace)
        self._owner = object()
        self._grants = GrantStore(db, incarnation, self._owner, now)

    def _active_product(self):
        path = _private_file(self._workspace, "drafts-v1.sqlite3")
        if not path.exists():
            raise Denied()
        with closing(DraftStore(path)) as drafts:
            return drafts.initial()["product"]

    def _fetch(self, product, reference):
        if product != self._active_product():
            raise Denied()
        response = evidence(self._workspace, "read_evidence", {
            "reference": reference, "start_line": None, "end_line": None,
        })
        if response["state"] != "passage":
            raise Denied()
        return response["passage"]

    def owner_action(self, name, value):
        try:
            if not isinstance(value, dict):
                raise Denied()
            if name == "issue_evidence_grant" and value.keys() == {"principal", "reference"}:
                product = self._active_product()
                self._fetch(product, value["reference"])
                grant = self._grants.issue(self._owner, value["principal"], product,
                                           value["reference"], READ_FIELDS, 900)
                return {"state": "issued", "product": product, **grant}
            if name == "revoke_evidence_grant" and value.keys() == {"id"}:
                self._grants.revoke(self._owner, value["id"])
                return {"state": "revoked"}
        except (Denied, LookupError, OSError, sqlite3.Error):
            pass
        return {"state": "unavailable"}

    def agent_read(self, value):
        try:
            return granted_read(value, self._grants, self._fetch)
        except sqlite3.Error:
            return {"state": "unavailable"}
