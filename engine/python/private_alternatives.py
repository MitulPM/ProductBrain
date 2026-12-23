"""Owner-local what-if variants. An alternative is simulation, never an accepted policy."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
from uuid import uuid4

if __package__:
    from .behavior_contract import Behavior, Situation, assess
else:
    from behavior_contract import Behavior, Situation, assess

_KEY = re.compile(r"[A-Za-z0-9:_-]{1,96}\Z")
_MAX_VARIANTS = 24


def _key(value):
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def _text(value):
    return isinstance(value, str) and 1 <= len(value) <= 320 and bool(value.strip()) and "\0" not in value


def _time(value):
    return type(value) is int and 0 <= value <= 2**63 - 1


def _keys(values):
    return isinstance(values, tuple) and len(values) <= 24 and all(map(_key, values)) and len(set(values)) == len(values)


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return sha256(_json(value).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class SimulationCase:
    id: str
    situation: Situation
    pin_control: bool = False


@dataclass(frozen=True)
class ModelOption:
    """A finite modeling input with explicit effects from the trusted simulator."""

    outcome: str
    effects: tuple[str, ...]

    def __post_init__(self):
        if not _text(self.outcome) or not _keys(self.effects):
            raise ValueError("An explicit modeled outcome is required.")


@dataclass(frozen=True)
class AcceptedBase:
    workspace: str
    audience: str
    rule: Behavior
    cases: tuple[SimulationCase, ...]
    # Exact immutable approved-event and receipt snapshots read from the owner repository.
    decision_bytes: bytes
    receipts_bytes: bytes
    options: tuple[ModelOption, ...]

    def __post_init__(self):
        def valid_case(row):
            if not isinstance(row, SimulationCase) or not _key(row.id) or type(row.pin_control) is not bool:
                return False
            situation = row.situation
            return (isinstance(situation, Situation)
                    and (situation.product, situation.feature) == (self.rule.product, self.rule.feature)
                    and _text(situation.action) and _text(situation.object)
                    and (situation.actor is None or _text(situation.actor))
                    and situation.extent in (None, "single", "next", "series")
                    and (situation.cohorts is None or _keys(situation.cohorts))
                    and (situation.facts is None or (isinstance(situation.facts, tuple)
                         and len(situation.facts) <= 24 and all(map(_text, situation.facts)))))

        if (not _key(self.workspace) or not _key(self.audience) or not isinstance(self.rule, Behavior)
                or not isinstance(self.cases, tuple) or not 1 <= len(self.cases) <= 64
                or not all(map(valid_case, self.cases))
                or not isinstance(self.options, tuple) or not 1 <= len(self.options) <= 12
                or not all(isinstance(option, ModelOption) for option in self.options)
                or len({option.outcome for option in self.options}) != len(self.options)
                or len({row.id for row in self.cases}) != len(self.cases)
                or not isinstance(self.decision_bytes, bytes) or not isinstance(self.receipts_bytes, bytes)
                or not (1 <= len(self.decision_bytes) <= 256 * 1024 and len(self.receipts_bytes) <= 256 * 1024)
                or self.rule.cohort is None or self.rule.outcome is None):
            raise ValueError("An accepted scoped base is required.")

    @property
    def digest(self):
        return _digest({
            "workspace": self.workspace, "audience": self.audience,
            "rule": asdict(self.rule),
            "cases": [asdict(row) for row in sorted(self.cases, key=lambda row: row.id)],
            "decision": sha256(self.decision_bytes).hexdigest(),
            "receipts": sha256(self.receipts_bytes).hexdigest(),
            "options": [asdict(option) for option in sorted(self.options, key=lambda option: option.outcome)],
        })


@dataclass(frozen=True)
class Change:
    label: str
    cohort: str
    outcome: str
    excludes: tuple[str, ...]
    extent: str
    expires_at: int | None = None

    def __post_init__(self):
        if (not _text(self.label) or not _key(self.cohort) or self.cohort == "all"
                or not _text(self.outcome) or not _keys(self.excludes) or self.cohort in self.excludes
                or self.extent not in ("single", "next", "series")
                or (self.expires_at is not None and not _time(self.expires_at))):
            raise ValueError("A bounded local variant is required.")


class Alternatives:
    """Trusted owner adapter. load_base(scope) may read, but no authority mutation is available."""

    def __init__(self, db, scope, owner, load_base):
        if (owner is None or not callable(load_base) or not isinstance(scope, tuple)
                or len(scope) != 4 or not all(map(_key, scope))):
            raise ValueError("A scoped local owner adapter is required.")
        self._db, self._scope, self._owner, self._load_base = db, scope, owner, load_base
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS private_alternatives (
                workspace TEXT NOT NULL, audience TEXT NOT NULL, product TEXT NOT NULL, feature TEXT NOT NULL,
                variant TEXT NOT NULL, revision TEXT NOT NULL, digest TEXT NOT NULL, edit TEXT NOT NULL,
                PRIMARY KEY(workspace,audience,product,feature,variant))""")

    def fork(self, authority, expected_digest, change):
        base = self._base(authority)
        if base is None:
            return {"state":"unavailable"}
        if expected_digest != base.digest:
            return {"state":"rebase_required"}
        if not isinstance(change, Change) or not self._valid(base, change):
            return {"state":"unavailable"}
        ident = uuid4().hex
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            count, = self._db.execute("""SELECT count(*) FROM private_alternatives
                WHERE workspace=? AND audience=? AND product=? AND feature=?""", self._scope).fetchone()
            if count >= _MAX_VARIANTS:
                return {"state":"variant_limit"}
            self._db.execute("INSERT INTO private_alternatives VALUES (?,?,?,?,?,?,?,?)",
                             (*self._scope, ident, base.rule.revision, base.digest, _json(asdict(change))))
        return {"state":"private_variant", "variant":ident, "base_revision":base.rule.revision,
                "base_digest":base.digest}

    def save_reviewed(self, authority, expected_digest, change, *, attempt, record_mapping):
        """Atomically save a reviewed unsaved alternative and its model inputs.

        The ordinary owner supplies an exact attempt and a narrowly scoped
        mapping persistence callback. A retry returns the same saved variant
        only if the original input binding, edit and mapping still match.
        """
        base=self._base(authority)
        if (base is None or expected_digest!=base.digest or not isinstance(change,Change)
                or not self._valid(base,change) or not isinstance(attempt,str)
                or re.fullmatch(r"[a-f0-9]{32}",attempt) is None or not callable(record_mapping)):
            return {"state":"unavailable"}
        edit=json.loads(_json(asdict(change)))
        result={"state":"private_variant","variant":attempt,"base_revision":base.rule.revision,"base_digest":base.digest}
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if self._base(authority)!=base:
                return {"state":"rebase_required"}
            existing=self._record(authority,attempt)
            if existing is not None:
                if (existing!={"variant":attempt,"base_revision":base.rule.revision,"base_digest":base.digest,"edit":edit}
                        or not record_mapping(self._db,True)):
                    return {"state":"unavailable"}
                return result
            count,=self._db.execute("""SELECT count(*) FROM private_alternatives
                WHERE workspace=? AND audience=? AND product=? AND feature=?""",self._scope).fetchone()
            if count>=_MAX_VARIANTS:return {"state":"variant_limit"}
            if not record_mapping(self._db,False):
                raise ValueError("Reviewed mapping no longer available.")
            self._db.execute("INSERT INTO private_alternatives VALUES (?,?,?,?,?,?,?,?)",
                (*self._scope,attempt,base.rule.revision,base.digest,_json(edit)))
            if self._base(authority)!=base:
                raise ValueError("Reviewed basis changed during save.")
        return result

    def rebase(self, authority, variant, *, expected_digest, change):
        # An explicit new fork never overwrites the old simulation or its export.
        old = self._record(authority, variant)
        if old is None or old["base_digest"] == expected_digest:
            return {"state":"unavailable"}
        return self.fork(authority, expected_digest, change)

    def simulate(self, authority, variant, *, at):
        base, record, error = self._fresh(authority, variant)
        if error or not _time(at):
            return {"state":error or "unavailable"}
        return self._simulation(base, record, at)

    def compare(self, authority, first, second, *, at):
        base = self._base(authority)
        if base is None or not _time(at) or first == second:
            return {"state":"unavailable"}
        a, b = self._record(authority, first), self._record(authority, second)
        if a is None or b is None:
            return {"state":"unavailable"}
        if a["base_digest"] != base.digest or b["base_digest"] != base.digest:
            return {"state":"rebase_required"}
        apply_a, apply_b = self._simulation(base, a, at), self._simulation(base, b, at)
        by_id = {row["id"]: row for row in apply_b["cases"]}
        differing = [r["id"] for r in apply_a["cases"]
                     if (r["state"], r["outcome"], r["reason"]) != (
                         by_id[r["id"]]["state"], by_id[r["id"]]["outcome"], by_id[r["id"]]["reason"])]
        return {"state":"variant_comparison", "first":apply_a, "second":apply_b, "differing":differing}

    def preview(self, authority, variant, *, at, selected):
        base, record, error = self._fresh(authority, variant)
        if error or not _time(at) or not _keys(selected) or not selected:
            return {"state":error or "unavailable"}
        trial = self._simulation(base, record, at)
        changes = {row["id"]: row for row in trial["cases"] if row["state"] == "changed"}
        if any(case not in changes for case in selected):
            return {"state":"unavailable"}
        return {"state":"draft_preview", "authority":"preview_only",
                "variant":variant, "base_revision":base.rule.revision, "base_digest":base.digest,
                "selected":sorted(selected), "case_edits":[changes[case] for case in sorted(selected)],
                "rule_edit":record["edit"], "controls":trial["controls"]}

    def export(self, authority, variant):
        if self._base(authority) is None:
            return {"state":"unavailable"}
        record = self._record(authority, variant)
        if record is None:
            return {"state":"unavailable"}
        portable = _json({"format":"productbrain-private-variant-v1", **record})
        return {"state":"portable_variant", "copy":portable, "discard_token":_digest(portable)}

    def discard(self, authority, variant, *, offered):
        if authority is not self._owner:
            return {"state":"unavailable"}
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            export = self.export(authority, variant)
            if export["state"] != "portable_variant" or offered != export["discard_token"]:
                return {"state":"unavailable"}
            self._db.execute("""DELETE FROM private_alternatives WHERE workspace=? AND audience=?
                AND product=? AND feature=? AND variant=?""", (*self._scope, variant))
        return {"state":"discarded", "variant":variant}

    def _base(self, authority):
        if authority is not self._owner:
            return None
        base = self._load_base(self._scope)
        if not isinstance(base, AcceptedBase) or self._scope != (
                base.workspace, base.audience, base.rule.product, base.rule.feature):
            return None
        return base

    def _record(self, authority, variant):
        if authority is not self._owner or not _key(variant):
            return None
        found = self._db.execute("""SELECT revision,digest,edit FROM private_alternatives WHERE
            workspace=? AND audience=? AND product=? AND feature=? AND variant=?""", (*self._scope, variant)).fetchone()
        if found is None:
            return None
        revision, digest, payload = found
        return {"variant":variant, "base_revision":revision, "base_digest":digest, "edit":json.loads(payload)}

    def _fresh(self, authority, variant):
        base = self._base(authority)
        record = self._record(authority, variant)
        if base is None or record is None:
            return None, None, "unavailable"
        if record["base_digest"] != base.digest:
            return None, None, "rebase_required"
        return base, record, None

    @staticmethod
    def _valid(base, change):
        return (change.extent == base.rule.extent
                and any(option.outcome == change.outcome and not set(option.effects).intersection(base.rule.forbidden)
                        for option in base.options)
                and (base.rule.cohort == "all" or change.cohort == base.rule.cohort)
                and any(
                    case.situation.cohorts is not None and change.cohort in case.situation.cohorts
                    and (not case.pin_control) and assess(base.rule, case.situation)["state"] == "applies"
                    for case in base.cases
                ))

    @classmethod
    def trial(cls, base, change, *, at):
        """Pure unsaved simulation on the trusted caller's exact accepted base."""
        if not isinstance(base, AcceptedBase) or not isinstance(change, Change) or not _time(at) or not cls._valid(base, change):
            return {"state":"unavailable"}
        # No variant identifier, writable connection, receipt or export token.
        result=cls._simulation(base, {"edit":json.loads(_json(asdict(change)))}, at)
        return {**result,"state":"trial_preview","base_digest":base.digest}

    @staticmethod
    def _simulation(base, record, at):
        edit = record["edit"]
        excluded = set(edit["excludes"]) | set(base.rule.exclusions)
        expired = edit["expires_at"] is not None and at >= edit["expires_at"]
        pinned_roles = dict(base.rule.controls)
        rows, controls = [], []
        for case in sorted(base.cases, key=lambda row: row.id):
            scenario = case.situation
            answer = assess(base.rule, scenario)
            original = answer.get("outcome")
            row = {"id":case.id, "baseline":original, "outcome":original, "state":"unchanged",
                   "reason":None, "evidence":list(base.rule.evidence),
                   "protected_effects":list(base.rule.forbidden)}
            if case.pin_control or scenario.actor in pinned_roles or answer["state"] == "protected":
                if original is None:
                    row.update(state="unknown", reason="control_not_resolved")
                else:
                    row.update(state="protected", reason="accepted_control")
                controls.append(case.id)
            elif answer["state"] == "unknown":
                row.update(state="unknown", reason=answer["reason"])
            elif answer["state"] != "applies":
                row.update(state="not_applicable", reason=answer.get("reason"))
            elif expired:
                row.update(reason="expired")
            elif scenario.cohorts is None:
                row.update(state="unknown", reason="cohort_not_recorded")
            elif excluded.intersection(scenario.cohorts):
                row.update(reason="excluded")
            elif edit["cohort"] not in scenario.cohorts:
                row.update(reason="outside_variant")
            elif original != edit["outcome"]:
                row.update(state="changed", outcome=edit["outcome"], reason="simulated_only")
            rows.append(row)
        return {"state":"simulated", **record, "at":at, "cases":rows, "controls":controls}
