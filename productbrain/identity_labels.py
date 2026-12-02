"""Comparison policy for product terminology, independent of identity authority."""

import unicodedata

NORMALIZATION_VERSION = f"nfc-casefold-space-v1-unicode-{unicodedata.unidata_version}"
MAX_QUERY_CHARS = 256


def comparison_key(label: str) -> str:
    """Normalize Unicode composition, casing and whitespace for exact comparison."""
    if not isinstance(label, str) or len(label) > MAX_QUERY_CHARS or "\0" in label:
        raise ValueError("Expected a label of at most 256 characters without NUL")
    composed = unicodedata.normalize("NFC", " ".join(label.split()))
    key = unicodedata.normalize("NFC", composed.casefold())
    if not key:
        raise ValueError("Expected a nonblank label")
    # Case folding can expand original characters. Keep every accepted key
    # within the input bound so it can be normalized again without error.
    if len(key) > MAX_QUERY_CHARS:
        raise ValueError("Normalized label exceeds 256 characters")
    return key
