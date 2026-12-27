"""Future fixed isolated service wrapper: preflight only; no Codex launch."""
import sys

# -I excludes arbitrary project path. Only the root-owned immutable module
# directory may be added to resolve the exact prepared service contract.
def main():
    sys.path.insert(0,"/opt/productbrain")
    from protected_recipient_service import child_preflight
    child_preflight()
    print("PB_RECIPIENT_PREFLIGHT=synthetic_only",file=sys.stderr)
    return 0

if __name__=="__main__":
    # No executable service admission until actual stock proof is reviewed.
    raise SystemExit(3)
