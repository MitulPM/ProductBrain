"""PRB-011 Stage 1: metadata-only public wheel acquisition. Never install/run DBOS."""
from email import policy
from email.parser import BytesParser
from hashlib import sha256
import io
import json
import platform
import re
import sys
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from zipfile import ZipFile

# Only the exact DBOS release and a fixed compatible candidate dependency set.
# Closure is independently checked from the actual downloaded wheel metadata.
PINS = {
    "dbos":"3.8.0", "pyyaml":"6.0.2", "python-dateutil":"2.9.0.post0",
    "six":"1.17.0", "croniter":"6.2.4", "psycopg":"3.2.10",
    "psycopg-binary":"3.2.10", "click":"8.1.8", "sqlalchemy":"2.0.43",
    "greenlet":"3.2.4", "typing-extensions":"4.15.0",
}
ROOT_SHA = "9a9b07a82fd9efd244868651d496cb1e9878e646b3b7390cd7df076639ab5250"
ROOT_FILENAME = "dbos-3.8.0-py3-none-any.whl"
MAX_JSON = 2 * 1024 * 1024
MAX_WHEEL = 16 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_METADATA = 512 * 1024


class Rejected(RuntimeError):
    """Only fixed reason codes are logged, never remote error bodies."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        raise Rejected("redirect_refused")


def checked_url(url, host):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != host or parsed.query
            or parsed.fragment or not re.fullmatch(r"/[A-Za-z0-9._+/-]+", parsed.path)
            or any(part in (".", "..", "") for part in parsed.path[1:].split("/"))):
        raise Rejected("non_public_pypi_url")
    return parsed.path


def fetch(url, host, limit, deadline):
    checked_url(url, host)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Rejected("acquisition_timeout")
    # Do not use ambient proxies, cookies, credentials or redirects.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(Request(url, headers={"User-Agent":"ProductBrain-wheel-lock/1"}),
                     timeout=min(12, remaining)) as response:
        size = response.headers.get("Content-Length")
        if size is not None and (not size.isdecimal() or int(size) > limit):
            raise Rejected("response_limit")
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise Rejected("response_limit")
    return payload


def select_wheel(release, name, pinned, tags):
    from pip._vendor.packaging.utils import canonicalize_name, parse_wheel_filename
    from pip._vendor.packaging.version import Version
    from pip._vendor.packaging.specifiers import SpecifierSet
    info = release["info"]
    if canonicalize_name(info["name"]) != name or Version(info["version"]) != Version(pinned) or info.get("yanked"):
        raise Rejected("release_identity")
    rank = {tag:index for index,tag in enumerate(tags)}
    choices = []
    for item in release["urls"]:
        filename = item.get("filename","")
        if item.get("packagetype") != "bdist_wheel" or item.get("yanked") or not filename.endswith(".whl"):
            continue
        wheel_name, wheel_version, _, wheel_tags = parse_wheel_filename(filename)
        if wheel_name != name or wheel_version != Version(pinned):
            raise Rejected("wheel_identity")
        matching = [rank[tag] for tag in wheel_tags if tag in rank]
        if not matching:
            continue
        if item.get("requires_python") and not SpecifierSet(item["requires_python"]).contains(platform.python_version(), prereleases=True):
            continue
        digest = item["digests"]["sha256"]
        size = item["size"]
        if (not re.fullmatch(r"[0-9a-f]{64}",digest) or type(size) is not int or not 0 < size <= MAX_WHEEL
                or checked_url(item["url"],"files.pythonhosted.org").split("/")[-1] != filename):
            raise Rejected("wheel_metadata")
        choices.append((min(matching), filename, digest, size, item["url"]))
    if not choices:
        raise Rejected("no_compatible_public_wheel")
    _, filename, digest, size, url = min(choices)
    if name == "dbos" and (filename != ROOT_FILENAME or digest != ROOT_SHA):
        raise Rejected("root_sha_mismatch")
    return {"name":name,"version":pinned,"filename":filename,"sha256":digest,"bytes":size}, url


def wheel_metadata(payload, entry):
    from pip._vendor.packaging.utils import canonicalize_name
    from pip._vendor.packaging.version import Version
    from pip._vendor.packaging.specifiers import SpecifierSet
    if len(payload) != entry["bytes"] or sha256(payload).hexdigest() != entry["sha256"]:
        raise Rejected("wheel_hash_mismatch")
    with ZipFile(io.BytesIO(payload)) as archive:
        files = [item for item in archive.infolist() if item.filename.endswith(".dist-info/METADATA")]
        if len(files) != 1 or files[0].file_size > MAX_METADATA:
            raise Rejected("wheel_metadata_limit")
        metadata = BytesParser(policy=policy.default).parsebytes(archive.read(files[0]))
    if (canonicalize_name(metadata["Name"]) != entry["name"]
            or Version(metadata["Version"]) != Version(entry["version"])):
        raise Rejected("wheel_metadata_identity")
    if metadata.get("Requires-Python") and not SpecifierSet(metadata["Requires-Python"]).contains(platform.python_version(), prereleases=True):
        raise Rejected("wheel_python_version")
    return metadata.get_all("Requires-Dist", []), metadata.get_all("Provides-Extra", [])


def active_dependencies(requirements, extras, provided, pins, env):
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name
    if not extras.issubset({canonicalize_name(extra) for extra in provided}):
        raise Rejected("unknown_extra")
    active = {}
    for text in requirements:
        requirement = Requirement(text)
        if not any(requirement.marker is None or requirement.marker.evaluate({**env,"extra":extra})
                   for extra in {""}|extras):
            continue
        name = canonicalize_name(requirement.name)
        # Do not delegate to an unconstrained resolver, follow direct URLs, or
        # admit another distribution/version based on package metadata.
        if requirement.url is not None:
            raise Rejected("direct_dependency_url_refused")
        if name not in pins or not requirement.specifier.contains(pins[name], prereleases=False):
            raise Rejected("unpinned_or_incompatible_dependency")
        active.setdefault(name,set()).update(canonicalize_name(extra) for extra in requirement.extras)
    return active


def acquire(fetch_public=fetch, *, pins=PINS):
    from pip._vendor.packaging.markers import default_environment
    from pip._vendor.packaging.tags import sys_tags
    if sys.platform != "linux" or platform.machine() != "x86_64" or sys.version_info[:2] != (3,12) or platform.python_implementation() != "CPython":
        raise Rejected("unexpected_runner_platform")
    deadline = time.monotonic() + 130
    tags = list(sys_tags())
    env = default_environment()
    requested = {"dbos":set()}
    verified = {}
    processed = {}
    requirements = {}
    total = 0
    while True:
        pending = sorted(name for name,extras in requested.items() if processed.get(name) != extras)
        if not pending:
            break
        name = pending[0]
        if name not in verified:
            raw = fetch_public("https://pypi.org/pypi/"+name+"/"+pins[name]+"/json","pypi.org",MAX_JSON,deadline)
            entry,url = select_wheel(json.loads(raw),name,pins[name],tags)
            total += entry["bytes"]
            if total > MAX_TOTAL or len(verified) >= len(pins):
                raise Rejected("total_acquisition_limit")
            payload = fetch_public(url,"files.pythonhosted.org",entry["bytes"],deadline)
            requirements[name] = wheel_metadata(payload,entry)
            verified[name] = entry
            del payload
        extras = set(requested[name])
        declared,provided = requirements[name]
        for dependency, requested_extras in active_dependencies(declared,extras,provided,pins,env).items():
            requested.setdefault(dependency,set()).update(requested_extras)
        processed[name] = extras
    return sorted(verified.values(),key=lambda entry:entry["name"])


def main():
    start = time.monotonic()
    try:
        entries = acquire()
        manifest = json.dumps(entries,sort_keys=True,separators=(",",":")).encode("ascii")
        print(json.dumps({"stage":"prb011-public-wheel-lock","status":"acquired_for_independent_review",
                          "elapsed_ms":round((time.monotonic()-start)*1000),
                          "manifest_sha256":sha256(manifest).hexdigest(),
                          "total_wheel_bytes":sum(item["bytes"] for item in entries),
                          "wheels":entries},sort_keys=True))
    except Exception as error:
        reason = str(error) if isinstance(error,Rejected) else "acquisition_or_metadata_error"
        print(json.dumps({"stage":"prb011-public-wheel-lock","status":"held",
                          "elapsed_ms":round((time.monotonic()-start)*1000),"reason":reason},sort_keys=True))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
