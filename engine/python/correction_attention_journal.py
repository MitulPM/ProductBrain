"""Owner-internal, exact linked-correction deferrals; not a scan or policy review.

The caller must be the serialized workspace owner. A connection to a separate
private journal is supplied by that boundary; this module grants neither file
access nor a renderer/agent operation. An unknown event never means quiet.
"""
from datetime import timezone, datetime
import sqlite3

if __package__:
    from .draft_api import action as draft_action
    from .local_product_diff import read_local_product_diff
    from .local_approval_store import _digest, _hex, _utc
else:
    from draft_api import action as draft_action
    from local_product_diff import read_local_product_diff
    from local_approval_store import _digest, _hex, _utc


class CorrectionAttentionJournal:
    def __init__(self, db, owner, *, read_only=False):
        self.db, self.owner = db, owner
        version=db.execute("PRAGMA user_version").fetchone()
        if version==(1,):
            return
        if read_only or version!=(0,) or db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise ValueError("Unsupported correction deferral store")
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS correction_deferrals (
                workspace TEXT NOT NULL, product TEXT NOT NULL, case_id TEXT NOT NULL,
                attempt TEXT NOT NULL, event TEXT NOT NULL, pin TEXT NOT NULL,
                recorded TEXT NOT NULL, until TEXT, receipt TEXT NOT NULL,
                PRIMARY KEY(workspace,product,case_id,attempt))""")
            db.execute("""CREATE INDEX IF NOT EXISTS correction_deferral_lookup
                ON correction_deferrals(workspace,product,case_id,event,recorded DESC)""")
            db.execute("PRAGMA user_version=1")

    def _now(self):
        now = self.owner.clock() if self.owner.clock is not None else datetime.now(timezone.utc)
        if not isinstance(now,datetime) or now.tzinfo is None:
            raise ValueError("Clock unavailable")
        return now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")

    def _resolve(self, request):
        """Use precisely the actual correction preview; no trusted renderer identity."""
        current = draft_action(self.owner.root,"read_draft",{
            "product":request["product"], "draft":request["draft"],"mode":"latest_saved"})
        if (current.get("state")!="draft" or current["record"]["body"]["active_case"]!=request["case_id"]
                or any(current["record"][k]!=request[k] for k in ("revision","receipt"))):
            return None
        result=read_local_product_diff(self.owner.root,self.owner,request,correction_preview=True)
        if result.get("state")!="baseline_needs_review" or "source_correction" not in result:
            return None
        correction=result["source_correction"]
        scope=(self.owner.workspace_binding,request["product"],request["case_id"])
        # Different linked bytes/references or approved receipt = different
        # event; merely saving the draft does not classify a material change.
        event=_digest({"scope":scope,"draft":request["draft"],
                       **{k:correction[k] for k in ("previous_receipt","original","replacement")}})
        pin=_digest({"event":event,"request":request,"session":self.owner.session})
        return scope,event,pin

    def read(self, authority, request):
        result={"state":"review_needed","coverage":"not_checked","correction":"unknown"}
        if authority is not self.owner:
            return {"state":"unavailable"}
        try:
            found=self._resolve(request)
            if found is None:
                return result
            scope,event,pin=found
            result.update(correction="linked_source_correction",event=event,pin=pin,deferred=False)
            rows=self.db.execute("""SELECT event,pin,recorded,until,receipt,attempt FROM correction_deferrals
                  WHERE workspace=? AND product=? AND case_id=?
                  ORDER BY CASE WHEN event=? THEN 0 ELSE 1 END, recorded DESC, rowid DESC LIMIT 1""",(*scope,event)).fetchone()
            if rows is not None:
                old_event,old_pin,recorded,until,receipt,attempt=rows
                now=self._now()
                expected=_digest({"scope":scope,"attempt":attempt,"event":old_event,"pin":old_pin,
                                  "recorded":recorded,"until":until})
                if receipt!=expected or _utc(recorded)>_utc(now):
                    return {"state":"review_needed","coverage":"not_checked","correction":"unknown"}
                if old_event == event:
                    result.update(deferred=until is None or _utc(now)<_utc(until),
                                  prior_deferral={"receipt":receipt,"recorded":recorded,"until":until})
                else:
                    result["earlier_deferral"]={"receipt":receipt,"recorded":recorded,"until":until}
                    result["change"]="different_linked_revision_or_approval"
            return result
        except (KeyError,TypeError,ValueError,sqlite3.Error,OSError):
            return result if result["correction"]=="unknown" else {"state":"review_needed","coverage":"not_checked","correction":"unknown"}

    def defer(self, authority, request, command):
        if authority is not self.owner:
            return {"state":"unavailable"}
        try:
            if type(command) is not dict or set(command)!={"choice","event","pin","attempt","until"} or command["choice"]!="defer":
                return {"state":"unavailable"}
            attempt=_hex(command["attempt"])
            _hex(command["event"],64)
            _hex(command["pin"],64)
            until=command["until"]
            if until is not None:
                _utc(until)
            now=self._now()
            found=self._resolve(request)
            if found is None:
                return {"state":"review_again"}
            scope,event,pin=found
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                existing=self.db.execute("""SELECT event,pin,recorded,until,receipt FROM correction_deferrals
                    WHERE workspace=? AND product=? AND case_id=? AND attempt=?""",(*scope,attempt)).fetchone()
                if existing is not None:
                    e,p,recorded,u,receipt=existing
                    expected=_digest({"scope":scope,"attempt":attempt,"event":e,"pin":p,"recorded":recorded,"until":u})
                    if e==event==command["event"] and p==command["pin"] and u==until and receipt==expected:
                        return {"state":"recorded","receipt":receipt}
                    return {"state":"review_again"}
                if event!=command["event"] or pin!=command["pin"] or (until is not None and _utc(until)<=_utc(now)):
                    return {"state":"review_again"}
                # Verify immediately before commit: owner serializes the
                # independent draft/evidence/approval stores.
                if self._resolve(request)!=found:
                    return {"state":"review_again"}
                # No repeated deferral of the same still-deferred event.
                old=self.read(authority,request)
                if old.get("event")!=event or old.get("deferred") is not False:
                    return {"state":"review_again"}
                receipt=_digest({"scope":scope,"attempt":attempt,"event":event,"pin":pin,"recorded":now,"until":until})
                self.db.execute("INSERT INTO correction_deferrals VALUES (?,?,?,?,?,?,?,?,?)",
                                (*scope,attempt,event,pin,now,until,receipt))
            return {"state":"recorded","receipt":receipt}
        except (KeyError,TypeError,ValueError,sqlite3.Error,OSError):
            return {"state":"unavailable"}
