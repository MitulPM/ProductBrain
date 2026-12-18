"""Loopback HTTP adapter for the ProductBrain reviewer and external clients."""

from base64 import b64encode
from hashlib import sha256
import json
import re
from threading import Lock
from mimetypes import guess_type
from datetime import datetime, timezone
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

STATIC = Path(__file__).with_name("static")
MODERN = STATIC / "modern"
DECISION_LAB = STATIC / "decision_lab"
DECISION_LAB_FALLBACK = Path(__file__).resolve().parent.parent / "decision-lab"
DECISION_FILES = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/landing.html": ("landing.html", "text/html"),
    "/fonts/geist-latin.woff2": ("fonts/geist-latin.woff2", "font/woff2"),
    "/fonts/newsreader-latin.woff2": ("fonts/newsreader-latin.woff2", "font/woff2"),
    "/media/desk-wide.webp": ("media/desk-wide.webp", "image/webp"),
    "/media/desk-phone.webp": ("media/desk-phone.webp", "image/webp"),
    "/media/sample-decision-brief.md": ("media/sample-decision-brief.md", "text/markdown"),
}
MAX_BODY = 2_000_000
ASSETS = {
    "/components": ("components.html", "text/html"),
    "/legacy": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/styles.css": ("styles.css", "text/css"),
}


PAGES = {"/", "/chat", "/graph", "/timeline", "/sources", "/jobs", "/evaluation", "/settings"}
ASSETS.update({path: ("workbench.html", "text/html") for path in PAGES})
ASSETS.update({f"/{name}.js": (f"{name}.js", "text/javascript") for name in ("chat", "views", "shell", "graph", "evidence", "operations", "settings")})
ASSETS.update({f"/{name}.css": (f"{name}.css", "text/css") for name in ("workbench", "views", "graph", "evidence", "operations")})


def provenance_summary(row):
    provenance = row.get("provenance")
    if not provenance:
        return {}
    return {"provenance": {key: value for key, value in provenance.items()
                           if key not in {"snapshot", "content"}}}


def graph_records(store, filters):
    from .retrieval import _eligible
    from .store import validate_date

    as_of = filters.get("as_of", [None])[0]
    recorded = filters.get("recorded_as_of", [None])[0]
    validate_date(as_of)
    validate_date(recorded)
    records = _eligible(store.history(), "temporal_graph", as_of, recorded)
    return [
        {key: value for key, value in row.items() if key not in {"text", "provenance"}}
        | provenance_summary(row)
        for row in records
    ]


def decision_lab_directory():
    return DECISION_LAB if (DECISION_LAB / "index.html").is_file() else DECISION_LAB_FALLBACK


def decision_lab_policy(html):
    """Allow only the exact shipped inline blocks; the standalone app can't fetch APIs."""
    normalized = html.replace(b"\r\n", b"\n").replace(b"\r", b"\n")

    def hashes(tag):
        pattern = rb"<" + tag + rb"(?:\s[^>]*)?>(.*?)</" + tag + rb"\s*>"
        return " ".join("'sha256-" + b64encode(sha256(block).digest()).decode("ascii") + "'"
                        for block in re.findall(pattern, normalized, flags=re.DOTALL | re.IGNORECASE)) or "'none'"

    return ("default-src 'none'; connect-src 'none'; img-src 'self' data:; font-src 'self'; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
            f"script-src {hashes(b'script')}; style-src {hashes(b'style')}")


class DeferredCompatibilityStore:
    """The default standalone page does not initialize the evidence database."""

    def __init__(self, path):
        self.path = path
        self._opened = None
        self._lock = Lock()

    def ensure(self):
        if self._opened is None:
            with self._lock:
                if self._opened is None:
                    from .store import Store
                    self._opened = Store(self.path)
        return self._opened

    def __getattr__(self, name):
        return getattr(self.ensure(), name)


def create_server(store, port=0, *, modern=True, decision_lab=False):
    """Create a loopback server without starting its request loop."""
    from .entity_lookup import LookupUnavailable
    from .workbench_review import BrowserReview, COOKIE

    browser_reviews = BrowserReview(store.path)

    class Handler(BaseHTTPRequestHandler):
        def review_cookie(self):
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
            except CookieError:
                return ""
            return cookie.value if cookie else ""

        def log_message(self, _format, *_args):
            # Requests and their error paths may contain source identifiers.
            pass

        def send_body(self, status, data, media_type, *, policy=None, review_cookie=True):
            self.send_response(status)
            self.send_header("Content-Type", f"{media_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", policy or "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
            if (review_cookie and media_type == "text/html" and not browser_reviews.valid(self.review_cookie())
                    and self.headers.get("Sec-Fetch-Site") in ("none", "same-origin")):
                self.send_header("Set-Cookie", f"{COOKIE}={browser_reviews.mint()}; HttpOnly; SameSite=Strict; Path=/")
            self.end_headers()
            self.wfile.write(data)

        def send_json(self, status, body):
            self.send_body(status, json.dumps(body).encode("utf-8"), "application/json")

        def fail_v4(self, status, code, message, **details):
            self.send_json(status, {"error": {"code": code, "message": message, **details}})

        def fail(self, status, message):
            self.send_json(status, {"schema_version": "1.0", "status": "error", "error": message})

        def check_origin(self):
            port = self.server.server_port
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if port == 80:
                hosts.update(("127.0.0.1", "localhost"))
            host = self.headers.get("Host")
            origin = self.headers.get("Origin")
            if host in hosts and (origin is None or origin == f"http://{host}"):
                return True
            self.fail(403, "Use the local ProductBrain address.")
            return False

        def read_json(self, max_size=MAX_BODY, *, strict=False):
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Use application/json.")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= max_size:
                raise ValueError("Send a nonempty JSON body of at most 2 MB.")
            try:
                raw = self.rfile.read(size).decode("utf-8")
                if strict:
                    from .proposal_v2 import _reject_constant, _strict_object
                    payload = json.loads(raw, object_pairs_hook=_strict_object, parse_constant=_reject_constant)
                else:
                    payload = json.loads(raw)
            except (UnicodeError, json.JSONDecodeError, RecursionError):
                raise ValueError("The request body must contain valid JSON.") from None
            if not isinstance(payload, dict):
                raise ValueError("The request body must be a JSON object.")
            return payload

        def do_GET(self):
            if not self.check_origin():
                return
            target = urlsplit(self.path)
            path = target.path
            try:
                if decision_lab and path in DECISION_FILES and not (path == "/" and re.search(r"(?:^|&)session=", target.query)):
                    name, media_type = DECISION_FILES[path]
                    file = decision_lab_directory() / name
                    if not file.is_file():
                        self.fail(404, "Decision Lab file not found.")
                        return
                    content = file.read_bytes()
                    self.send_body(200, content, media_type,
                                   policy=decision_lab_policy(content) if media_type == "text/html" else None,
                                   review_cookie=False)
                    return
                if path.startswith("/api/") and isinstance(store, DeferredCompatibilityStore):
                    store.ensure()
                if path.startswith("/ui/assets/"):
                    name = path.removeprefix("/ui/assets/")
                    if "/" in name or not name or name.startswith("."):
                        self.fail(404, "Asset not found.")
                        return
                    file = MODERN / "assets" / name
                    if not file.is_file():
                        self.fail(404, "Asset not found. Build the React workbench first.")
                        return
                    self.send_body(200, file.read_bytes(), guess_type(file.name)[0] or "application/octet-stream")
                    return
                if modern and (path in PAGES | {"/components"} or path.startswith("/sources/")):
                    index = MODERN / "index.html"
                    if index.is_file():
                        self.send_body(200, index.read_bytes(), "text/html")
                        return
                asset = ASSETS.get(path)
                if path.startswith("/sources/"):
                    asset = ASSETS["/sources"]
                if asset:
                    name, media_type = asset
                    self.send_body(200, (STATIC / name).read_bytes(), media_type)
                elif path.startswith("/api/v5/workbench/knowledge/"):
                    from .workbench_knowledge import read

                    result = read(store, path.rsplit("/", 1)[1],
                                  parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=16))
                    self.send_json(200, result) if result is not None else self.fail_v4(404, "not_found", "No matching canonical record.")
                elif path == "/api/v4/models":
                    from .answers import provider_status
                    from .semantic import status

                    self.send_json(200, {"answer": provider_status(), "semantic": status()})
                elif path in {"/api/v2/graph", "/api/v2/timeline"}:
                    from .workbench import graph, timeline

                    filters = {key: values[0] for key, values in parse_qs(urlsplit(self.path).query).items()}
                    model = graph if path.endswith("/graph") else timeline
                    self.send_json(200, model(store, filters))
                elif path == "/api/v1/graph":
                    self.send_json(200, {"records": graph_records(store, parse_qs(urlsplit(self.path).query))})
                elif path == "/api/v1/jobs":
                    from .proposals import jobs

                    self.send_json(200, {"jobs": jobs(store)})
                elif path == "/api/v1/history":
                    fields = ("id", "version_id", "title", "kind", "synthetic", "date",
                              "recorded_at", "state", "edges", "entities")
                    self.send_json(200, {"records": [
                        {key: row[key] for key in fields if key in row} | provenance_summary(row)
                        for row in store.history()
                    ]})
                elif path.startswith("/api/v1/sources/"):
                    try:
                        source = store.source(unquote(path.removeprefix("/api/v1/sources/")))
                    except LookupError:
                        source = None
                    if source is None:
                        self.fail(404, "Source version not found.")
                    else:
                        self.send_json(200, source)
                else:
                    self.fail(404, "Page or endpoint not found.")
            except LookupUnavailable as error:
                messages = {"stale_projection": "The workspace projection is stale. Refresh it before looking up canonical knowledge.",
                            "unsupported_schema": "Run the explicit workspace migration with a fresh backup.",
                            "label_index_requires_migration": "Run migration 4 or later to search labels and aliases.",
                            "invalid_product_scope": "Choose an existing product partition."}
                self.fail_v4(409, error.code, messages.get(error.code, "Canonical workspace data is incomplete."))
            except ValueError as error:
                self.fail(400, str(error))
            except Exception:
                self.fail(500, "Could not read the requested information.")

        def do_POST(self):
            if not self.check_origin():
                return
            path = urlsplit(self.path).path
            try:
                if path.startswith("/api/") and isinstance(store, DeferredCompatibilityStore):
                    store.ensure()
                if path == "/api/v5/workbench/knowledge/source-plan":
                    from .source_plan import plan
                    self.send_json(200, plan(store.path, self.read_json(strict=True)))
                    return
                if path.startswith("/api/v5/workbench/review/"):
                    if (self.headers.get("Origin") != f'http://{self.headers.get("Host")}'
                            or self.headers.get("Sec-Fetch-Site") != "same-origin"
                            or self.headers.get("X-ProductBrain-Review") != "workbench"
                            or not browser_reviews.valid(self.review_cookie())):
                        self.fail_v4(403, "review_origin", "Start review from the local ProductBrain workbench.")
                        return
                    result = browser_reviews.dispatch(
                        self.review_cookie(), path.rsplit("/", 1)[1], self.read_json(2_700_000, strict=True))
                    self.send_json(200, result)
                    return
                payload = self.read_json()
                if path.startswith("/api/v4/"):
                    self.post_v4(path, payload)
                elif path == "/api/v1/context":
                    question = payload.get("question")
                    if not isinstance(question, str) or not 0 < len(question.strip()) <= 500:
                        raise ValueError("Enter a question between 1 and 500 characters.")
                    modes = ("keyword", "vector", "graph", "temporal_graph")
                    mode = payload.get("mode", "temporal_graph")
                    if mode not in modes:
                        raise ValueError("Choose a supported retrieval mode.")
                    for field in ("as_of", "recorded_as_of"):
                        if payload.get(field) is not None and not isinstance(payload[field], str):
                            raise ValueError("Date filters must be strings.")
                    result = store.query(question.strip(), mode=mode, as_of=payload.get("as_of"),
                                         recorded_as_of=payload.get("recorded_as_of"),
                                         source_version_ids=payload.get("source_version_ids"),
                                         source_kind=payload.get("source_kind"))
                    self.send_json(200, result)
                elif path == "/api/v1/import":
                    records = payload.get("records")
                    if not isinstance(records, list):
                        raise ValueError("Provide a records array.")
                    self.send_json(200, store.ingest(records))
                elif path in {"/api/v1/jobs/preview", "/api/v1/jobs/apply"}:
                    from .proposals import preview, review

                    if path.endswith("/apply"):
                        if not isinstance(payload.get("accepted_ids"), list):
                            raise ValueError("Select items to approve")
                        result = review(store, payload.get("proposal"), payload["accepted_ids"],
                                        rejected_ids=payload.get("rejected_ids"))
                    else:
                        result = preview(store, payload.get("proposal"))
                    self.send_json(200, result)
                elif path == "/api/v2/evaluation":
                    self.send_json(200, run_evaluation(raw=True))
                elif path == "/api/v1/evaluation":
                    self.send_json(200, run_evaluation())
                else:
                    self.fail(404, "Endpoint not found.")
            except LookupUnavailable as error:
                self.fail_v4(409, error.code, "Canonical planning requires a current, scoped workspace.")
            except ValueError as error:
                if path.startswith("/api/v4/"):
                    self.fail_v4(400, "invalid_request", str(error))
                else:
                    self.fail(400, str(error))
            except Exception:
                if path.startswith("/api/v4/"):
                    self.fail_v4(500, "internal_error", "Could not complete the request.")
                else:
                    self.fail(500, "Could not complete the request.")

        def post_v4(self, path, payload):
            from .answers import AnswerError, answer
            from .context import evidence, with_paths
            from .proposals import preview, review, validate
            from .semantic import SemanticUnavailable

            try:
                if path == "/api/v4/context":
                    result = evidence(store, payload)
                elif path == "/api/v4/answer":
                    result = with_paths(answer(store, payload))
                elif path == "/api/v4/evaluation":
                    result = run_evaluation(raw=True)
                    from uuid import uuid4

                    result["run_id"] = str(uuid4())
                elif path in {"/api/v4/proposals/validate", "/api/v4/proposals/preview",
                              "/api/v4/proposals/apply"}:
                    bundle = payload.get("proposal")
                    if path.endswith("/validate"):
                        result = validate(bundle)
                    elif path.endswith("/preview"):
                        result = preview(store, bundle)
                    else:
                        accepted = payload.get("accepted_ids")
                        if not isinstance(accepted, list):
                            raise ValueError("Select items to approve")
                        result = review(store, bundle, accepted, rejected_ids=payload.get("rejected_ids"))
                    if result["status"] == "error":
                        errors = result.get("errors", [])
                        conflict = any("already records a different review" in error.get("message", "")
                                       for error in errors)
                        self.fail_v4(409 if conflict else 422, "proposal_conflict" if conflict
                                     else "invalid_proposal", "Proposal could not be accepted.", details=errors)
                        return
                else:
                    self.fail_v4(404, "not_found", "Endpoint not found.")
                    return
            except SemanticUnavailable as error:
                self.fail_v4(503, "semantic_unavailable", str(error))
                return
            except AnswerError as error:
                self.fail_v4(error.status, error.code, str(error))
                return
            self.send_json(200, result)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(store, port=8000, *, legacy=False, decision_lab=False):
    if decision_lab and not (decision_lab_directory() / "index.html").is_file():
        raise RuntimeError("Decision Lab assets missing. Build the packaged assets before installing.")
    if not legacy and not decision_lab and not (MODERN / "index.html").is_file():
        raise RuntimeError("React workbench assets missing. Run npm --prefix web ci and npm --prefix web run build before installing, or use serve --legacy.")
    with create_server(store, port, modern=not legacy, decision_lab=decision_lab) as server:
        print(f"ProductBrain running at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def run_evaluation(*, raw=False):
    from tempfile import TemporaryDirectory

    from .evaluation import evaluate
    from .store import Store

    with TemporaryDirectory(prefix="productbrain-evaluation-") as directory:
        report = evaluate(Store(Path(directory) / "reference.sqlite3"))
    completed_at = datetime.now(timezone.utc).isoformat()
    if raw:
        return {**report, "completed_at": completed_at}
    failures = []
    for row in report["results"]:
        reasons = []
        if row["missing_gold_source_ids"]:
            reasons.append("Missing relevant evidence")
        if not row["status_matches"]:
            reasons.append("Unexpected answer status")
        if row["historical_temporal_correct"] is False:
            reasons.append("Historical evidence mismatch")
        if row["citation_matches"] != row["citation_count"]:
            reasons.append("Citation text mismatch")
        if reasons:
            failures.append({
                "id": row["id"], "mode": row["mode"], "snapshot": row["snapshot"],
                "reasons": reasons,
            })
    return {
        "summary": report["summary"],
        "completed_at": completed_at,
        "evidence_limit": report["settings"]["context_budget"]["evidence_limit"],
        "failures": failures,
    }
