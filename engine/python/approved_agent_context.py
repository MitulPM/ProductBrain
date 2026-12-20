"""Bounded read projection for a managed local qualification, not a grant issuer.

The trusted caller must originate the binding after a human-selected scope and
must independently authenticate the local host before exposing any result.
Approval does not authorize transport, a model turn or a proposal.
"""
from dataclasses import dataclass
import json
import re
from time import monotonic
from datetime import datetime, timezone

if __package__:
    from .local_approval_store import _hex
else:
    from local_approval_store import _hex

_REF=re.compile(r"[0-9a-f]{32}#text\Z")


@dataclass(frozen=True)
class ReadBinding:
    product: str
    case_id: str
    receipt: str
    version: int
    reference: str
    expires_monotonic: float

    def __post_init__(self):
        _hex(self.product); _hex(self.case_id); _hex(self.receipt)
        if (type(self.version) is not int or self.version<1 or not isinstance(self.reference,str)
                or not _REF.fullmatch(self.reference) or type(self.expires_monotonic) not in (float,int)
                or not 0<self.expires_monotonic<float("inf")):
            raise ValueError("Select the exact approved decision and one local citation.")


def read_context(owner, binding, reference, *, clock=monotonic, wall=None):
    """Re-read active authority and evidence every time; no raw text is sent."""
    if (not isinstance(binding,ReadBinding) or reference!=binding.reference
            or clock()>=binding.expires_monotonic):
        return {}
    now=(wall or (lambda: datetime.now(timezone.utc)))().astimezone(timezone.utc).isoformat().replace("+00:00","Z")
    live=owner("read_baseline",{"product":binding.product,"case_id":binding.case_id,"recorded_at":now,"effective_at":now})
    if live.get("state")!="accepted" or (live.get("receipt"),live.get("version"))!=(binding.receipt,binding.version):
        return {}
    try:
        selected=live["selection"]
        basis=selected["basis"]
        if (basis["product"],basis["case_id"])!=(binding.product,binding.case_id):
            return {}
        pins=[{"reference":p["reference"],"start_line":p["start_line"],"end_line":p["end_line"]}
              for p in basis["pins"] if p["reference"]==reference]
        if len(pins)!=1 or len(basis["pins"])!=1 or clock()>=binding.expires_monotonic:
            return {}
        facts=selected["metadata"]
        # Deliberately exclude product hints, raw source bytes/digest, user
        # paths, principal, recorded workspace and unrelated/historical facts.
        payload={"schema":"productbrain-managed-baseline-v1","case":binding.case_id,
            "decision":{"receipt":binding.receipt,"version":binding.version},
            "conditions":facts["conditions"],"outcome":facts["outcome"],"protections":facts["protections"],
            "exclusions":facts["exclusions"],"questions":facts["questions"],"citation":pins[0],
            "scope_limits":"This is the selected approved case, not an evaluation of other customers."}
        text=json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":"))
        if len(text.encode("utf-8"))>12*1024:
            return {}
        return {"reference":reference,"quote":text}
    except (KeyError,TypeError,ValueError):
        return {}
