from dataclasses import replace
from unittest import TestCase

from engine.python.approved_build_target import ReviewedChecks,ObservedBuild,active_identity,bind
from engine.python.implementation_evidence import ObservationRecord,ObservationSnapshot,Artifact
from engine.python.local_build_evaluation import verify_selected_build


class BuildEvaluationTest(TestCase):
    def setUp(self):
        self.accepted={"state":"accepted","receipt":"a"*32,"version":1,
                       "selection":{"basis":{"incarnation":"b"*32,"product":"c"*32,"case_id":"d"*32},
                                    "metadata":{"outcome":"Guest comments without adding a seat"}}}
        self.checks=ReviewedChecks("a"*32,1,active_identity(self.accepted)[-1],"e"*32,10,True)
        self.build=ObservedBuild("f"*64,"linux-disposable","1"*32,100)
        self.target,_=bind(self.accepted,self.checks,self.build)
    def observation(self,name,value):
        interaction=name=="comment"
        return ObservationRecord(self.target,name,value,"boolean" if interaction else "seats",110,112,
            "comment-readback" if interaction else "billing-readback",Artifact(name+"#artifact","a"*64,None,None),
            "machine_checked","independent", "interaction-record" if interaction else "seat-record", name,"producer")
    def test_precise_missing_or_mismatch_with_concurrent_review_recheck(self):
        scope=("c"*32,"d"*32,"a"*32,"e"*32,self.build.run)
        def run(rows,complete=True):
            return verify_selected_build(scope,live=lambda _:(self.accepted,self.checks,self.build),now=lambda:120,
                admitted=lambda target:ObservationSnapshot(target,True,complete,rows))
        comment=self.observation("comment",True)
        seat11=self.observation("billing",11)
        wrong=run((comment,seat11))
        indexed={c["id"]:c["status"] for c in wrong["checks"]}
        self.assertEqual(indexed,{"billing":"mismatch","comment":"pass"})
        self.assertFalse(wrong["all_pass"])
        self.assertFalse(run((comment,))["all_pass"])
        self.assertTrue(run((comment,self.observation("billing",10)))["all_pass"])
        states=iter([(self.accepted,self.checks,self.build),(self.accepted,self.checks,replace(self.build,run="2"*32))])
        self.assertEqual(verify_selected_build(scope,live=lambda _:next(states),now=lambda:120,
            admitted=lambda target:ObservationSnapshot(target,True,True,(comment,seat11)))["state"],"unverified")
