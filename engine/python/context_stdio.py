"""Bounded stdio for one read operation; no caller role or secret in argv."""
import json

if __package__:
    from .operations import MAX_BODY, _constant, _pairs, _error
else:
    from operations import MAX_BODY, _constant, _pairs, _error

EXIT = {"invalid":2, "oversized":2, "denied":3, "unavailable":3,
        "conflict":4, "temporary":5}


def run(source, output, diagnostic, read):
    """The supplied adapter resolves workspace/lease before dispatch."""
    try:
        raw = source.read(MAX_BODY + 1)
        if not isinstance(raw,bytes):
            response = _error("invalid")
        elif len(raw)>MAX_BODY:
            response = _error("oversized")
        else:
            try:
                message = json.loads(raw.decode("utf-8","strict"),object_pairs_hook=_pairs,
                                     parse_constant=_constant)
            except (ValueError,RecursionError):
                message = None
            if (not isinstance(message,dict) or message.keys() != {"request","grant"}
                    or not isinstance(message["request"],dict) or not isinstance(message["grant"],str)
                    or len(message["grant"]) != 64
                    or any(c not in "0123456789abcdef" for c in message["grant"])):
                response = _error("invalid")
            else:
                response = read(message["request"],message["grant"])
    except (OSError,TimeoutError):
        response = _error("temporary")
    if not isinstance(response,dict) or type(response.get("ok")) is not bool:
        response = _error("temporary")
    channel = json.dumps(response,ensure_ascii=True,separators=(",",":"))
    if len(channel)>MAX_BODY:
        response = _error("temporary")
        channel = json.dumps(response,ensure_ascii=True,separators=(",",":"))
    output.write(channel+"\n")
    if response["ok"]:
        return 0
    error = response.get("error")
    code = error.get("code") if isinstance(error,dict) else None
    if not isinstance(code,str) or code not in EXIT:
        code = "temporary"
    diagnostic.write(f"ProductBrain context read: {code}\n")
    return EXIT[code]
