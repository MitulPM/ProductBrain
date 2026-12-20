from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

from engine.python.approved_build_target import bind,active_identity,ObservedBuild,ReviewedChecks


class ApprovedBuildTargetTests(TestCase):
    def setUp(self):
        self.active={"state":"accepted","receipt":"a"*32,"version":1,
                     "selection":{"basis":{"incarnation":"b"*32,"product":"c"*32,"case_id":"d"*32,
                                           "pins":[{"reference":"e"*32+"#text"}]},
                                  "metadata":{"outcome":"Guest can comment."}}}
        self.check=ReviewedChecks("a"*32,1,active_identity(self.active)[-1],"f"*32,10,True)
        self.build=ObservedBuild("a"*64,"disposable-linux","1"*32,1000)

    def test_explicit_expectations_independent_of_prose_and_each_other(self):
        target,checks=bind(self.active,self.check,self.build)
        self.assertEqual((target.product,target.case,target.build),("c"*32,"d"*32,"a"*64))
        self.assertEqual([(c.id,c.expected,c.category) for c in checks],
                         [("comment",True,"interaction"),("billing",10,"billing")])
        self.assertNotEqual(target,bind(self.active,replace(self.check,expected_seats=11),self.build)[0])

    def test_declined_stale_or_changed_receipt_and_pins_refuse(self):
        for change in ("state","receipt","version","pin"):
            approved=deepcopy(self.active)
            if change=="pin":
                approved["selection"]["basis"]["pins"][0]["reference"]="a"*32+"#text"
            else:
                approved[change]={"state":"needs_review","receipt":"4"*32,"version":2}[change]
            with self.subTest(change=change),self.assertRaises(ValueError):
                bind(approved,self.check,self.build)

    def test_crossed_run_environment_or_build_produces_different_targets(self):
        target=bind(self.active,self.check,self.build)[0]
        for observed in (replace(self.build,artifact_digest="b"*64),replace(self.build,run="2"*32),
                         replace(self.build,environment="different")):
            self.assertNotEqual(bind(self.active,self.check,observed)[0],target)
        with self.assertRaises(ValueError):
            replace(self.check,expected_seats=True)
