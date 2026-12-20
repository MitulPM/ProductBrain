"""Fixed synthetic qualification of passive markup; not a real host session."""
from dataclasses import replace
from html.parser import HTMLParser

if __package__:
    from .host_case_view import CaseKey, Request, Review, Host, MIME, EXTENSION, UNAVAILABLE, read_resource, view
else:
    from host_case_view import CaseKey, Request, Review, Host, MIME, EXTENSION, UNAVAILABLE, read_resource, view


class _Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag,dict(attrs)))


def replay():
    key=CaseKey("fixture","firline","r2","guest","fixture-grant")
    request=Request(key,"fixture1",20)
    protected="Keep ten paid seats after a guest comment."
    qualifier="Only for newly invited guests; earlier invitations are undecided."
    wording="<b>Can guests comment without another paid seat?</b>"
    record=Review(key,"Firline",wording,"Guest comments",(protected,),(qualifier,),("policy#text",))
    host=Host(True,True,{"extensions":{EXTENSION:{"mimeTypes":[MIME]}}})
    reads=[]

    def accept(asked):
        reads.append(asked)
        return record if asked==request else None

    def registered(asked):
        return "productbrain://review/firline/guest/r2" if asked==key else None

    result=view(request,host,now=10,resolve=accept,registered_open=registered)
    text=result["content"][0]["text"]
    resource=result["resource"]
    markup=resource["text"]
    parsed=_Markup()
    parsed.feed(markup)
    blocked={"script","link","style","a","iframe","frame","img","form","button","svg","video"}
    passive=not any(tag in blocked or any(name.startswith("on") or name in ("href","src") for name in attrs)
                    for tag,attrs in parsed.tags)
    capabilities_refused=view(request,replace(host,app_support_verified=False,native_handler_verified=False),
                              now=10,resolve=accept,registered_open=registered)
    bad_target=view(request,host,now=10,resolve=accept,registered_open=lambda asked:"https://example.invalid/")
    expired=view(request,host,now=20,resolve=accept,registered_open=registered)
    resource_refused=read_resource(resource["uri"],request,host,now=10,resolve=lambda asked:None)
    return {"state":"host_case_view_replay","fixture_only":True,"text_parity":all(x in text and x in markup for x in (protected,qualifier,"policy#text")),
            "escaped":wording not in markup and "&lt;b&gt;" in markup,"passive":passive,
            "network_denied":resource["_meta"]["ui"]["csp"]["connectDomains"]==[] and "connect-src" in markup,
            "unsupported_text_only":set(capabilities_refused)=={"content"} and capabilities_refused["content"]==result["content"],
            "exact_local_open":result["trusted_action"]=={"label":"Open exact revision in ProductBrain",
                "url":"productbrain://review/firline/guest/r2","purpose":"inspect-only"} and "productbrain://" not in markup,
            "foreign_open_denied":"trusted_action" not in bad_target,"expired_scope_generic":expired=={"content":[{"type":"text","text":UNAVAILABLE}]},
            "resource_reauthorizes":resource_refused is None and read_resource(resource["uri"],request,host,now=10,resolve=accept)==resource,
            "no_policy_effect":not ({"approve","send","write","postMessage"} & result.keys()) and bool(reads)}
