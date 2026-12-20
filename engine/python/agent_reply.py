"""Correlate local observations with one trusted work claim, not product approval."""
from dataclasses import dataclass
import re

if __package__:
    from .local_jobs import JobUnavailable, Lease
else:
    from local_jobs import JobUnavailable, Lease

IDENT = re.compile(r"[a-zA-Z0-9:_-]{1,96}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class ReplyUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class Binding:
    workspace: str
    product: str
    revision: int
    packet: str
    agent: str
    cases: tuple[str, ...]

    def describe(self):
        if (not all(isinstance(v, str) and IDENT.fullmatch(v) for v in (self.workspace, self.product, self.agent))
                or type(self.revision) is not int or self.revision < 1
                or not isinstance(self.packet, str) or not DIGEST.fullmatch(self.packet)
                or not isinstance(self.cases, tuple) or not 1 <= len(self.cases) <= 24
                or not all(isinstance(v, str) and IDENT.fullmatch(v) for v in self.cases)
                or len(set(self.cases)) != len(self.cases)):
            raise ReplyUnavailable("Work is unavailable.")
        return {"workspace": self.workspace, "product": self.product, "revision": self.revision,
                "packet": self.packet, "agent": self.agent, "cases": sorted(self.cases)}


@dataclass(frozen=True)
class Session:
    """Construct only after a trusted local grant has been reauthorized."""
    workspace: str
    product: str
    agent: str
    effects: frozenset[str]
    cases: frozenset[str]
    expires: int


class Replies:
    def __init__(self, jobs, current, *, intake=True):
        self.jobs = jobs
        self.current = current
        self.intake = intake

    def open(self, work, binding):
        return self.jobs.enqueue(work, binding.describe())

    def _session(self, session, binding, effect):
        scope = binding.describe()
        if (not isinstance(session, Session) or effect not in session.effects
                or not set(scope["cases"]) <= session.cases or type(session.expires) is not int or self.jobs.now() >= session.expires
                or (session.workspace, session.product, session.agent)
                != (binding.workspace, binding.product, binding.agent)):
            raise ReplyUnavailable("Work is unavailable.")
        return scope

    def submit(self, session, binding, lease, reply, *, before_commit=None):
        if not self.intake:
            raise ReplyUnavailable("Reply intake is unavailable.")
        scope = self._session(session, binding, "submit-evidence")
        if (not isinstance(lease, Lease) or binding != self.current(lease.job) or lease.body != scope
                or not isinstance(reply, dict) or reply.keys() != {"work", "claim", "packet", "observations"}
                or reply["work"] != lease.job or type(reply["claim"]) is not int or reply["claim"] != lease.fence
                or reply["packet"] != binding.packet):
            raise ReplyUnavailable("Work is unavailable.")
        items = reply["observations"]
        if (not isinstance(items, list) or not 1 <= len(items) <= 24
                or any(not isinstance(row, dict) or row.keys() != {"case", "observation"}
                       or row["case"] not in scope["cases"]
                       or not isinstance(row["observation"], str)
                       or not 1 <= len(row["observation"]) <= 512 for row in items)):
            raise ReplyUnavailable("Work is unavailable.")
        if len({row["case"] for row in items}) != len(items):
            raise ReplyUnavailable("Work is unavailable.")
        value = {"binding": scope, "claim": lease.fence, "observations": sorted(items, key=lambda row: row["case"])}
        prior = self.jobs.recover(lease.job)
        if prior is not None:
            if prior["input_digest"] != lease.input_digest or prior["result"] != value:
                raise ReplyUnavailable("Work is unavailable.")
            return {"state": "already-recorded", "receipt": prior["receipt"]}
        try:
            receipt = self.jobs.complete(lease, value, before_commit=before_commit)
        except (JobUnavailable, ValueError) as error:
            raise ReplyUnavailable("Work is unavailable.") from error
        return {"state": "recorded-evidence", "receipt": receipt}

    def history(self, session, binding, work):
        scope = self._session(session, binding, "read-history")
        saved = self.jobs.recover(work)
        if saved is None or saved["result"].get("binding") != scope:
            raise ReplyUnavailable("Work is unavailable.")
        return {"state": "historical-evidence", "receipt": saved["receipt"],
                "observations": saved["result"]["observations"]}

    def request(self, session, binding, work):
        scope = self._session(session, binding, "read-request")
        exact = self.jobs.describe(work)
        if exact is None or exact["input"] != scope:
            raise ReplyUnavailable("Work is unavailable.")
        return {"state": "request", "work": work, "binding": scope}
