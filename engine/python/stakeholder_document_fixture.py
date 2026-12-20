"""Disposable document data only. Not a production reader or an export grant."""
from hashlib import sha256
import json

if __package__:
    from .stakeholder_document import DocumentBinding, Figure, Provenance, render_document
else:
    from stakeholder_document import DocumentBinding, Figure, Provenance, render_document

CONTROL = "Guest comments must not add a paid seat. Existing editors retain access."
CAVEAT = "Annual consenting customers only, at their next scheduled renewal."
RTL = "الضيوف يمكنهم التعليق دون إضافة مقعد مدفوع."
EXACT = tuple(f"discardable-revision-{i}#text" for i in range(1,9))


def sample(audience="qa"):
    if audience == "qa":
        rows = [
            {"id":"private-guest-check","kind":"case","wording":CONTROL,
             "required":True,"protected":True,"sources":list(EXACT)},
            {"id":"private-annual-check","kind":"qualifier","wording":CAVEAT,
             "required":True,"protected":True,"sources":[EXACT[0]]},
            {"id":"private-qa-note","kind":"open-question","wording":RTL,
             "required":True,"protected":False,"sources":[EXACT[-1]]},
            {"id":"private-gap","kind":"open-question",
             "wording":"Investigate every required test condition. Long condition: "+"ConditionBoundary"*25,
             "required":True,"protected":False,"sources":[]},
        ]
        preview = {"audience":"qa","scope":{"product":"private-product","cohort":"private-cohort","revision":"internal-r4",
                                          "excluded":["private-exclusion"]},"records":rows,"omittedOptional":0}
        supplements = {"provenance":tuple(Provenance(ref,f"Original verification note {i}",
                       f"Read-only fixture sample · checkpoint {i}",
                       ("Exact fixture clip %d. " % i)+
                       "Only the selected conditions are covered. Existing editors retain access. "
                       "Check the result in the same build and record uncertainty for unsupported cases. "*12)
                       for i,ref in enumerate(EXACT,1)),
                       "figures":(Figure("A three-point sequence: scope the case, check the safeguard, verify the result.",
                                         "Review sequence: case, safeguard, result."),)}
    elif audience == "investor":
        preview={"audience":"investor","records":[
            {"kind":"Behavior","text":CONTROL,"protected":True},
            {"kind":"Qualifier","text":CAVEAT,"protected":True},
            {"kind":"Open question","text":"Commercial outcomes are not verified.","protected":False},
        ]}
        supplements = {}
    else:
        raise ValueError("This fixture supports QA and investor audiences only.")
    source=json.dumps(preview,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")
    binding=DocumentBinding("private-product","private-cohort","internal-r4","private-decision",
                            "private-decision-r4",audience+"-fixture-viewer",audience,"selection-v1","template-v1",
                            "authority-v1",sha256(source).hexdigest())
    return source,binding,supplements


def fixture_reviewed_manifest():
    # This is a fixed synthetic authority result, not a callback inferred
    # from a caller's requested scope, audience or revisions.
    return sample("investor")[1]


def rendered(audience="qa"):
    preview,binding,supplements=sample(audience)
    return render_document(preview,binding,read_reviewed_manifest=fixture_reviewed_manifest,**supplements)
