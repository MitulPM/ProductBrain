"""Owner-side grant controls; no agent can reach these through the read adapter."""
from contextlib import closing
from pathlib import Path
import sqlite3
from base64 import b64decode

if __package__:
    from .draft_store import DraftStore
    from .evidence_api import _private_file, action as evidence
    from .grant_reader import read as granted_read
    from .grant_store import Denied, GrantStore
    from .operations import Authority, invoke
else:
    from draft_store import DraftStore
    from evidence_api import _private_file, action as evidence
    from grant_reader import read as granted_read
    from grant_store import Denied, GrantStore
    from operations import Authority, invoke

# This slice shares only the exact bytes and their citation. The adapter does
# not see other fields; add broader scopes only after their UI can show them.
READ_FIELDS = ("bytes", "reference")
CLI_PRINCIPAL = "productbrain-cli-v1"
MCP_PRINCIPAL = "productbrain-mcp-v1"


class LocalAuthority:
    def __init__(self, workspace, incarnation, db, now=None):
        self._workspace = Path(workspace)
        self._incarnation = incarnation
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

    def owner_action(self, name, value, *, fixture_expiry=False):
        try:
            if not isinstance(value, dict):
                raise Denied()
            if name == "issue_evidence_grant" and value.keys() == {"principal", "reference"}:
                product = self._active_product()
                self._fetch(product, value["reference"])
                grant = self._grants.issue(self._owner, value["principal"], product,
                                           value["reference"], READ_FIELDS, 1 if fixture_expiry else 900)
                return {"state": "issued", "product": product, **grant}
            if name == "revoke_evidence_grant" and value.keys() == {"id"}:
                self._grants.revoke(self._owner, value["id"])
                return {"state": "revoked"}
        except (Denied, LookupError, OSError, sqlite3.Error):
            pass
        return {"state": "unavailable"}

    def agent_read(self, value):
        try:
            if isinstance(value,dict) and value.get("principal") in (CLI_PRINCIPAL,MCP_PRINCIPAL):
                raise Denied()
            return granted_read(value, self._grants, self._fetch)
        except Denied:
            return {"state":"unavailable"}
        except sqlite3.Error:
            return {"state": "unavailable"}

    def cli_read(self, value):
        return self._host_read(value, CLI_PRINCIPAL)

    def mcp_read(self, value):
        return self._host_read(value, MCP_PRINCIPAL)

    def _host_read(self, value, principal):
        request = value.get("request") if isinstance(value,dict) and value.keys() == {"request","grant"} else None
        lease = None
        try:
            if isinstance(request,dict) and isinstance(request.get("args"),dict):
                path = _private_file(self._workspace, "drafts-v1.sqlite3")
                uri = path.resolve(strict=True).as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri,uri=True)) as db:
                    row = db.execute("SELECT product FROM draft_workspace WHERE slot=1").fetchone()
                if row is None:
                    raise Denied()
                lease = self._grants.authorize(token=value["grant"],principal=principal,
                    product=row[0],operation="read_evidence",
                    reference=request["args"].get("reference"),fields=READ_FIELDS)
        except (Denied, OSError, sqlite3.Error):
            pass
        auth = (None if lease is None else Authority(self._incarnation,lease.product,lease.principal,
                                                    frozenset({"context:read"}),lease.expires))
        def fetch(authorized, ref):
            try:
                if lease is None or lease.reference != ref or lease.product != authorized.product:
                    raise Denied()
                self._grants.require_current(lease)
                raw = self._grants.deliver(lease,self._fetch(lease.product,ref))
                return {"reference":ref,"revision":ref.split("#",1)[0],"passage":ref,
                        "quote":b64decode(raw["bytes"],validate=True).decode("utf-8","strict")}
            except (Denied, ValueError, sqlite3.Error):
                return None
        try:
            now=self._grants._checked_now()
        except Denied:
            # Maintain generic transport denial even when the clock itself
            # fails; do not invoke any fetch or expose the cause.
            auth=None
            now=0
        return invoke(request,auth,workspace=self._incarnation,now=now,fetch=fetch)
