"""Process-local browser review capabilities for the trusted loopback workbench."""

import base64
import binascii
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from threading import Lock

from . import identity_review, proposal_v2
from .proposal_contract import MAX_BYTES
from .review_v2 import PREVIEW_SECONDS, ReviewSession, _selection

COOKIE = "pb_workbench_review"


@dataclass
class Draft:
    owner: str
    service: ReviewSession
    raw: bytes
    preview: dict
    expires: float
    confirmation: tuple | None = None


class BrowserReview:
    def __init__(self, path):
        self.path = path
        self.secret = secrets.token_bytes(32)
        self.lock = Lock()
        self.drafts = {}

    def mint(self):
        nonce = secrets.token_hex(24)
        return f"{nonce}.{hmac.digest(self.secret, nonce.encode(), 'sha256').hex()}"

    def valid(self, cookie):
        nonce, sep, signature = cookie.partition(".")
        return bool(sep and re.fullmatch(r"[0-9a-f]{48}", nonce) and re.fullmatch(r"[0-9a-f]{64}", signature) and
                    hmac.compare_digest(signature, hmac.digest(self.secret, nonce.encode(), "sha256").hex()))

    def dispatch(self, owner, step, payload):
        if not self.valid(owner):
            raise PermissionError("Open the local workbench to start a review")
        if step in ("inspect", "start", "receipt"):
            if step == "inspect":
                _fields(payload, {"file", "mode"})
            elif step == "start":
                _fields(payload, {"file", "mode"}, {"create_product"})
            else:
                _fields(payload, {"file", "mode"}, {"accepted_ids", "rejected_ids"})
            mode = payload["mode"]
            if mode not in ("identity", "v2"):
                raise ValueError("Unsupported review type")
            raw = _bytes(payload["file"])
            service = identity_review.IdentityReviewSession(self.path) if mode == "identity" else ReviewSession(self.path)
            if step == "inspect":
                return ({"status": "valid", "operation": identity_review.action(raw)[0]} if mode == "identity"
                        else proposal_v2.validate(raw))
            if step == "receipt":
                return (service.receipt(raw) if mode == "identity" else
                        service.receipt(raw, payload.get("accepted_ids", []), payload.get("rejected_ids", [])))
            create = payload.get("create_product", False)
            if type(create) is not bool or (mode == "identity" and create):
                raise ValueError("Invalid product creation selection")
            preview = service.preview(raw) if mode == "identity" else service.preview(raw, create_product=create)
            handle = secrets.token_urlsafe(24)
            with self.lock:
                self._expire()
                if len(self.drafts) >= 32:
                    raise ValueError("Too many open reviews; cancel an existing review or wait for expiry")
                self.drafts[handle] = Draft(owner, service, raw, preview, time.monotonic() + PREVIEW_SECONDS)
            rendered = {k: v for k, v in preview.items() if k != "preview_id"}
            if mode == "v2":
                rendered["items"] = [{k: v for k, v in item.items() if k != "content"}
                                     for item in preview["items"]]
            return {**rendered, "handle": handle}

        if step not in ("prepare", "apply", "cancel"):
            raise ValueError("Unknown review operation")
        required = {"handle", "challenge", "confirmation"} if step == "apply" else {"handle"}
        optional = {"accepted_ids", "rejected_ids"} if step == "prepare" else ()
        _fields(payload, required, optional)
        with self.lock:
            self._expire()
            handle = payload["handle"]
            draft = self.drafts.get(handle) if isinstance(handle, str) else None
            if draft is None or draft.owner != owner:
                raise ValueError("Review is absent or expired; open a fresh preview")
            if step == "cancel":
                del self.drafts[handle]
                return {"status": "cancelled"}
            identity = isinstance(draft.service, identity_review.IdentityReviewSession)
            if step == "prepare":
                if identity:
                    if payload.keys() != {"handle"}:
                        raise ValueError("Identity review authorizes one exact operation")
                    selection = ([], [])
                else:
                    selection = _selection(draft.preview["dependencies"], payload.get("accepted_ids", []),
                                           payload.get("rejected_ids", []))
                    if any(set(draft.preview["dependencies"][item]) - set(selection[0]) for item in selection[0]):
                        raise ValueError("Accept all required dependencies before preparing approval")
                challenge = secrets.token_urlsafe(24)
                phrase = f"APPLY {secrets.token_hex(3).upper()}"
                draft.confirmation = (challenge, phrase, selection)
                return {"challenge": challenge, "phrase": phrase,
                        "accepted_ids": selection[0], "rejected_ids": selection[1]}
            if draft.confirmation is None or tuple(payload[k] for k in ("challenge", "confirmation")) != draft.confirmation[:2]:
                raise ValueError("Confirm the exact prepared review")
            selection = draft.confirmation[2]
            draft.confirmation = None
            # Hold the short-lived capability lock through consumption. SQLite
            # still performs the authoritative cross-session concurrency checks.
            token = draft.preview["preview_id"]
            result = (draft.service.apply(draft.raw, token, confirmed=True) if identity else
                      draft.service.apply(draft.raw, token, *selection, confirmed=True))
            del self.drafts[handle]
            return result

    def _expire(self):
        now = time.monotonic()
        for key in [key for key, draft in self.drafts.items() if draft.expires <= now]:
            del self.drafts[key]


def _fields(payload, required, optional=()):
    if not required <= payload.keys() or payload.keys() - (required | set(optional)):
        raise ValueError("Unexpected review request fields")


def _bytes(encoded):
    try:
        if not isinstance(encoded, str):
            raise ValueError("Upload an exact JSON file")
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, UnicodeError) as error:
        raise ValueError("Invalid review file encoding") from error
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Upload a nonempty JSON file of at most 2 MB")
    return raw
