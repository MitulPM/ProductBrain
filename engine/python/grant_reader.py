"""Read-only grant adapter; no owner issuance or policy operations."""

if __package__:
    from .grant_store import Denied
else:
    from grant_store import Denied


def read(request, grants, fetch_exact):
    required = {"token", "principal", "product", "operation", "reference", "fields"}
    try:
        if not isinstance(request, dict) or request.keys() != required:
            raise Denied()
        lease = grants.authorize(**request)
        # Use the server-validated lease, never a second caller-provided scope.
        grants.require_current(lease)
        passage = fetch_exact(lease.product, lease.reference)
        return {"state": "evidence", "fields": grants.deliver(lease, passage)}
    except (Denied, LookupError, OSError):
        # The denial never serializes the token, scope, title, counts or errors
        # from a denied provider call.
        return {"state": "unavailable"}
