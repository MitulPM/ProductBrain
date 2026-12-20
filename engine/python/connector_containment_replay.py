"""Repeatable conformance using only in-memory captures; no network or provider bindings."""
from dataclasses import replace

if __package__:
    from .connector_containment import ContainmentFixture,FLOWS,FixtureBinding,FixtureEnvelope,FixtureGrant,settings_projection
else:
    from connector_containment import ContainmentFixture,FLOWS,FixtureBinding,FixtureEnvelope,FixtureGrant,settings_projection


def sample(adapter, generation=1):
    flow = FLOWS[adapter]
    binding = FixtureBinding(adapter,"fictional-workspace","fictional-product","fixture-"+adapter,"selected-source")
    grant = FixtureGrant(binding,generation,150,frozenset(flow.request_fields))
    envelope = FixtureEnvelope(flow.synthetic_destination,"read",flow.request_fields)
    # Scalar literals, not credentials, live source text or actual query inputs.
    values = {name:(0 if name in ("numerator","denominator") else "fixture-"+name) for name in flow.locally_visible_fields}
    return binding,grant,envelope,values


def replay():
    harness = ContainmentFixture()
    private_quiet = True
    adapters = tuple(adapter for adapter,flow in FLOWS.items() if flow.synthetic_destination)
    for adapter in adapters:
        _,grant,envelope,_ = sample(adapter)
        private_quiet &= not harness.install_fixture_grant(grant,100) and harness.begin(grant,envelope,100) is None
    private_quiet &= not harness.captures

    harness.enable_fixture_mode()
    approved_only = True
    read_only = True
    captured_fields = True
    for adapter in adapters:
        binding,grant,envelope,values = sample(adapter)
        approved_only &= harness.install_fixture_grant(grant,100)
        approved_only &= harness.begin(grant,replace(envelope,destination=envelope.destination+".foreign.invalid"),100) is None
        approved_only &= harness.begin(grant,replace(envelope,fields=(*envelope.fields,"unapproved_field")),100) is None
        read_only &= harness.begin(grant,replace(envelope,operation="write"),100) is None
        read_only &= harness.begin(grant,replace(envelope,operation="agent_forward"),100) is None
        ticket = harness.begin(grant,envelope,100)
        approved_only &= harness.finish(ticket,binding,{**values,"discarded_metadata":"fixture-marker"},90,100)=="retained"
        retained = harness.retained(binding,owner_may_inspect=True)
        captured_fields &= len(retained)==1 and set(dict(retained[0].fields))==set(values)
    expected={(name,FLOWS[name].synthetic_destination,tuple(sorted(FLOWS[name].request_fields))) for name in adapters}
    approved_only &= len(harness.captures)==len(adapters) and {
        (row.adapter,row.destination,row.fields) for row in harness.captures}==expected

    binding,grant,envelope,values = sample("github")
    pending = harness.begin(grant,envelope,105)
    before = len(harness.captures)
    harness.revoke(binding)
    quarantine = (harness.finish(pending,binding,values,102,106)=="quarantined"
                  and harness.begin(grant,envelope,106) is None and len(harness.captures)==before
                  and harness.quarantined==1)
    kept = harness.retained(binding,owner_may_inspect=True)
    retained_scoped = (len(kept)==1 and kept[0].recorded_at==100 and kept[0].observed_at==90
                       and not harness.retained(binding,owner_may_inspect=False)
                       and not harness.retained(replace(binding,product="foreign-product"),owner_may_inspect=True))

    local,_,_,local_values = sample("selected-files")
    unrelated = harness.local_preview(local,local_values,100,110,explicitly_selected=True)
    other,other_grant,other_envelope,other_values = sample("linear")
    unrelated &= harness.finish(harness.begin(other_grant,other_envelope,110),other,other_values,108,110)=="retained"
    wait = harness.begin(other_grant,other_envelope,111)
    before = len(harness.captures)
    harness.disconnect_all()
    disconnected = (harness.finish(wait,other,other_values,111,112)=="quarantined"
                    and harness.begin(other_grant,other_envelope,112) is None and len(harness.captures)==before
                    and harness.local_preview(local,local_values,111,112,explicitly_selected=True))
    deletion_separate = (not harness.delete_retained(binding,separately_confirmed=False)
                         and harness.retained(binding,owner_may_inspect=True)==kept
                         and harness.delete_retained(binding,separately_confirmed=True)
                         and not harness.retained(binding,owner_may_inspect=True))
    honest_manifest = all(settings_projection(name)["live_qualified"] is False
                          and settings_projection(name)["classification"]=="fixture_and_template_only"
                          for name in FLOWS)
    return {"state":"connector_containment_replay","fixture_only":True,"private_quiet":bool(private_quiet),
            "approved_hosts_fields_only":bool(approved_only and captured_fields),"read_only":bool(read_only),
            "quarantined_after_revoke":bool(quarantine),"scoped_dated_retention":bool(retained_scoped),
            "unrelated_available":bool(unrelated),"global_off":bool(disconnected),
            "deletion_separate":bool(deletion_separate),"manifest_live_unverified":bool(honest_manifest)}
