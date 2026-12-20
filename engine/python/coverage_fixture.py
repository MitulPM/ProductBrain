"""Installed fixture for freshness and owner-controlled visibility."""
from dataclasses import replace
if __package__:
    from .source_coverage import Input, Source, changed_dependents, coverage
else:
    from source_coverage import Input, Source, changed_dependents, coverage


def exercise():
    pilot = Source("relay","plan-pilot","r1","connected",910)
    general = Source("relay","plan-general","r1","connected",910)
    corrupt = Source("relay","damaged-file","r1","corrupt",None)
    alien = Source("other","plan-pilot","r3","connected",950)
    expected = {"guest-access":{"plan-pilot","damaged-file"},
                "billing":{"plan-general"},"unknown-policy":{"unseen"}}
    allowed = {"plan-pilot","plan-general","damaged-file"}
    projections = (Input("relay","guest-access","plan-pilot","r1",910,("Check earlier invites.",)),
                   Input("relay","billing","plan-general","r1",910,("Tax threshold unverified.",)))
    current = (pilot,general,corrupt,alien)
    disconnected = (replace(pilot,state="revoked"),general,corrupt,alien)
    restored_source = replace(pilot,revision="r2",checked_at=960)
    reconnected = (restored_source,general,corrupt,alien)
    changed = changed_dependents("relay",allowed,expected,disconnected,reconnected)
    def view(sources, rows=projections, access=allowed, enabled=True):
        result = coverage("relay",access,expected,sources,rows,now=965,fresh_for=90,enabled=enabled)
        return result,{r["object"]:{i["source"]:i["state"] for i in r["inputs"]} for r in result["objects"]}
    first,state = view(current)
    _,disabled = view(disconnected)
    _,stale = view(reconnected)
    update = (*[i for i in projections if (i.object,i.source) not in changed],
              replace(projections[0],revision="r2",verified_at=960))
    _,fresh = view(reconnected,update)
    hidden,_ = view(reconnected,access=set())
    recovery,_ = view(reconnected,update,enabled=False)
    return {"state":"coverage_fixture",
            "unaffected":state["billing"] == disabled["billing"] == stale["billing"] == fresh["billing"]
                         == {"plan-general":"verified"},
            "revoked":disabled["guest-access"]["plan-pilot"] == "revoked",
            "stale":stale["guest-access"]["plan-pilot"] == "stale",
            "changed_only":changed == (("guest-access","plan-pilot"),) and
                           fresh["guest-access"]["plan-pilot"] == "verified",
            "corrupt_local":fresh["guest-access"]["damaged-file"] == "corrupt",
            "hidden":hidden == {"state":"no_visible_sources","objects":[],"timestamps":[]} and
                     "unknown-policy" not in state,
            "timestamps_only":recovery["state"] == "timestamps_only" and recovery["objects"] == []
                              and recovery["timestamps"] == [
                                 {"source":"damaged-file","last_verified":None},
                                 {"source":"plan-general","last_verified":910},
                                 {"source":"plan-pilot","last_verified":960}],
            "questions":any(r.get("questions") == ("Tax threshold unverified.",)
                            for obj in first["objects"] for r in obj["inputs"])}
