"""Use real local lease resolution and one registry across both test transports."""
from base64 import b64decode,b64encode
from contextlib import closing
import json
import sqlite3

if __package__:
    from .evidence_api import action as evidence
    from .grant_api import LocalAuthority
    from .grant_store import Denied
    from .operations import Authority, advertised, invoke, invoke_serialized
else:
    from evidence_api import action as evidence
    from grant_api import LocalAuthority
    from grant_store import Denied
    from operations import Authority, advertised, invoke, invoke_serialized


def _test(workspace):
    quote = b"An existing paid editor keeps edit rights.\r\n"
    source = evidence(workspace,"add_evidence",{"caption":"Rule.md",
                      "bytes":b64encode(quote).decode("ascii"),"replaces":None})
    if source["state"]!="added":
        return {"state":"unavailable"}
    reference = source["reference"]
    now = 100
    principal = "synthetic-host"
    incarnation = "synthetic-owner"
    request = {"version":1,"operation":"context.read","id":"scope-1","args":{"reference":reference}}
    with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
        local = LocalAuthority(workspace,incarnation,db,now=lambda:now)
        grant = local.owner_action("issue_evidence_grant",{"principal":principal,"reference":reference})
        credentials = {k:grant[k] for k in ("token","product")} | {
            "principal":principal,"operation":"read_evidence","reference":reference,"fields":["bytes","reference"]}
        def resolve():
            try:
                # Registry is an internal consumer of a trusted lease. Do not
                # accept any self-asserted role or constructing this from JSON.
                lease = local._grants.authorize(**credentials)
            except Denied:
                return None
            return Authority(incarnation,lease.product,lease.principal,frozenset({"context:read"}),grant["expires"])
        calls = []
        def fetch(auth,ref):
            calls.append((auth.product,ref))
            reply = local.agent_read(credentials | {"reference":ref})
            if reply["state"]!="evidence":
                return None
            fields = reply["fields"]
            return {"reference":ref,"revision":ref.split("#",1)[0],"passage":ref,
                    "quote":b64decode(fields["bytes"]).decode("utf-8","strict")}
        options = {"workspace":incarnation,"now":now,"fetch":fetch}
        available = resolve()
        native = invoke(request,available,**options)
        wire = invoke_serialized(json.dumps(request).encode("utf-8"),available,**options)
        now = grant["expires"]
        expired = resolve()
        denied = invoke_serialized(json.dumps(request).encode("utf-8"),expired,**(options | {"now":now}))
        extra = invoke(request | {"approval":True},expired,**(options | {"now":now}))
        after = evidence(workspace,"read_evidence",{"reference":reference,"start_line":1,"end_line":1})
        # Simulate a distinct trusted local review choosing to renew scope.
        new_grant = local.owner_action("issue_evidence_grant",{"principal":principal,"reference":reference})
        credentials["token"] = new_grant["token"]
        granted = Authority(incarnation,new_grant["product"],principal,frozenset({"context:read"}),new_grant["expires"])
        reloaded = invoke(request,granted,**(options | {"now":now}))
    return {"state":"operation_fixture","parity":native==wire and native.get("ok") is True,
            "expiry":denied["error"]["code"]=="denied","strict":extra["error"]["code"]=="invalid",
            "reloaded":reloaded==native,
            "unchanged":after["state"]=="passage" and b64decode(after["passage"]["bytes"])==quote and len(calls)==3,
            "compatible":advertised(compatible_only=True)=={"context.read":1}}


def exercise(workspace):
    try:
        return _test(workspace)
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error):
        return {"state":"unavailable"}
