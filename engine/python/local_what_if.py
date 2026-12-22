"""Scoped owner-authored simulation; never writes a product decision or evidence."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import sqlite3
from dataclasses import replace

if __package__:
    from .private_alternatives import AcceptedBase, Alternatives, Change, ModelOption, SimulationCase
    from .behavior_contract import Behavior, Situation
    from .local_product_diff import read_local_product_diff
else:
    from private_alternatives import AcceptedBase, Alternatives, Change, ModelOption, SimulationCase
    from behavior_contract import Behavior, Situation
    from local_product_diff import read_local_product_diff

UNAVAILABLE = {"state":"unavailable"}
_ACTION_ARGS={
    "basis":set(),"model":{"mapping"},"fork":{"mapping","digest","change"},
    "compare":{"mapping","first","second","at"},"preview":{"mapping","variant","at","selected"},
    "simulate":{"mapping","variant","at"},"export":{"mapping","variant","local_only"},
    "discard":{"mapping","variant","offered"},
}

def _bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",",":"), ensure_ascii=True).encode("ascii")

def action(owner, payload):
    """Owner desktop dispatch only. All modeling assumptions are explicitly supplied."""
    try:
        if type(payload) is not dict or type(payload.get("action")) is not str:
            return UNAVAILABLE
        step=payload["action"]
        if step not in _ACTION_ARGS or set(payload)!={"scope","baseline_receipt","action"}|_ACTION_ARGS[step]:
            return UNAVAILABLE
        scope, receipt = (payload[k] for k in ("scope","baseline_receipt"))
        if step=="export" and payload["local_only"] is not True:
            return UNAVAILABLE
        if step=="fork" and (type(payload["change"]) is not dict or set(payload["change"])!={"label","outcome","excludes","expires_at"}):
            return UNAVAILABLE
        if type(scope) is not dict or set(scope)!={"product","draft","case_id","revision","receipt"}:
            return UNAVAILABLE
        now = owner.clock() if owner.clock else datetime.now(timezone.utc)
        utc = now.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
        selection={"product":scope["product"],"case_id":scope["case_id"],"recorded_at":utc,"effective_at":utc}
        def read():
            diff=read_local_product_diff(owner.root,owner,scope)
            accepted=owner("read_baseline",selection)
            if (diff.get("state")!="draft_comparison" or accepted.get("state")!="accepted"
                or diff["accepted"]["receipt"]!=receipt or accepted["receipt"]!=receipt):
                return None
            return accepted if read_local_product_diff(owner.root,owner,scope)==diff and owner("read_baseline",selection)==accepted else None
        accepted=read()
        if accepted is None:
            return UNAVAILABLE
        basis, meta=accepted["selection"]["basis"],accepted["selection"]["metadata"]
        path=owner.root/"local-private-variants-v1.sqlite3"
        mapping_key=sha256(_bytes({"scope":scope,"baseline":receipt,"selection":accepted["selection"]})).hexdigest()
        if step=="basis":
            remembered=None
            if path.exists():
                with closing(owner._open(path,read_only=True)) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='private_model_inputs'").fetchone():
                        row=db.execute("SELECT mapping FROM private_model_inputs WHERE binding=?",(mapping_key,)).fetchone()
                        remembered=json.loads(row[0]) if row else None
            if read()!=accepted:
                return UNAVAILABLE
            return {"state":"model_basis","receipt":receipt,"metadata":meta,"pins":basis["pins"],"remembered":remembered}
        mapping=payload["mapping"]
        if set(mapping)!={"action","object","actor","cohort","secondary_cohort","extent","condition","outcome","controls","exclusions","options","confirmed"} or mapping["confirmed"] is not True:
            return UNAVAILABLE
        if meta["conditions"]!=[{"condition":mapping["condition"]}] or meta["outcome"]!=mapping["outcome"]:
            return UNAVAILABLE
        if meta["protections"]["state"]!="recorded" or [row["text"] for row in mapping["controls"]]!=meta["protections"]["items"]:
            return UNAVAILABLE
        if meta["exclusions"]["state"]=="unknown" or [row["text"] for row in mapping["exclusions"]]!=meta["exclusions"]["items"]:
            return UNAVAILABLE
        product, case=scope["product"],scope["case_id"]
        cohort, extent=mapping["cohort"],mapping["extent"]
        secondary=mapping["secondary_cohort"]
        if not secondary or secondary in (cohort,"all"):
            return UNAVAILABLE
        if mapping["actor"] in [row["actor"] for row in mapping["controls"]]:
            return UNAVAILABLE
        controls=tuple((row["actor"],row["text"]) for row in mapping["controls"])
        exclusions=tuple(row["cohort"] for row in mapping["exclusions"])
        # Exact source locators and recorded protections are input, not measured effects.
        refs=tuple(dict.fromkeys(pin["reference"] for pin in basis["pins"]))
        rule=Behavior(product,case,case,str(accepted["version"]),mapping["action"],mapping["object"],
              mapping["actor"],extent,cohort,(mapping["condition"],),meta["outcome"],exclusions,
              tuple(meta["protections"]["items"]),controls,refs)
        main=Situation(product,case,rule.action,rule.object,rule.actor,extent,(cohort,),rule.conditions)
        cases=(SimulationCase(case,main),SimulationCase("secondary-cohort",replace(main,cohorts=(cohort,secondary))),SimulationCase("unknown-cohort",replace(main,cohorts=None)),
            SimulationCase("different-extent",replace(main,extent=next(x for x in ("single","next","series") if x!=extent))),
            *(SimulationCase(f"protection-{i}",replace(main,actor=actor),True) for i,(actor,_) in enumerate(controls)))
        options=tuple(ModelOption(row["outcome"],tuple(row["effects"])) for row in mapping["options"])
        base=AcceptedBase(owner.workspace_binding,"owner",rule,cases,_bytes({"selection":accepted["selection"],"scope":scope,"mapping":mapping}),_bytes(receipt),options)
        model_scope=(owner.workspace_binding,"owner",product,case)
        if step!="model" and not path.exists():
            return UNAVAILABLE
        try:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with closing(owner._open(path)) as db:
            # Alternatives manages its own explicit transactions; use ordinary sqlite
            # transaction mode so its context manager commits atomically.
            db.isolation_level="DEFERRED"
            authority=object()
            model=Alternatives(db,model_scope,authority,lambda s:base if s==model_scope and read()==accepted else None)
            if step=="fork":
                if payload.get("digest")!=base.digest:
                    return UNAVAILABLE
                edit=payload["change"]
                if edit["excludes"] not in ([],[secondary]):
                    return UNAVAILABLE
                return model.fork(authority,base.digest,Change(edit["label"],cohort,edit["outcome"],tuple(edit["excludes"]),extent,edit["expires_at"]))
            if step=="model":
                if read()!=accepted:
                    return UNAVAILABLE
                with db:
                    db.execute("CREATE TABLE IF NOT EXISTS private_model_inputs(binding TEXT PRIMARY KEY,mapping TEXT NOT NULL)")
                    db.execute("INSERT INTO private_model_inputs VALUES (?,?) ON CONFLICT(binding) DO UPDATE SET mapping=excluded.mapping",
                               (mapping_key,_bytes(mapping).decode("ascii")))
                rows=db.execute("SELECT variant,edit FROM private_alternatives WHERE workspace=? AND audience=? AND product=? AND feature=? AND digest=? ORDER BY rowid",(*model_scope,base.digest)).fetchall()
                return {"state":"model_ready","digest":base.digest,"variants":[{"id":r[0],"edit":json.loads(r[1])} for r in rows],"pins":basis["pins"],"metadata":meta}
            if step=="compare":
                return model.compare(authority,payload["first"],payload["second"],at=payload["at"])
            if step=="preview":
                return model.preview(authority,payload["variant"],at=payload["at"],selected=tuple(payload["selected"]))
            if step in {"export","discard"} and model.simulate(authority,payload["variant"],at=0).get("state")!="simulated":
                return UNAVAILABLE
            if step=="export" and payload.get("local_only") is True:
                return model.export(authority,payload["variant"])
            if step=="discard":
                return model.discard(authority,payload["variant"],offered=payload["offered"])
            if step=="simulate":
                return model.simulate(authority,payload["variant"],at=payload["at"])
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,AttributeError):
        pass
    return UNAVAILABLE
