from pathlib import Path
import tempfile,unittest
from scripts.b1_guest_suspend import signed_image_reuse as r

class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.source=self.root/'source';self.target=self.root/'target'
        for d in (self.source,self.target):d.mkdir(mode=0o700)
        self.env={'GITHUB_ACTIONS':'true','RUNNER_ENVIRONMENT':'github-hosted','GITHUB_EVENT_NAME':'pull_request',
                  'GITHUB_REPOSITORY':'MitulPM/ProductBrain','GITHUB_SHA':'a'*40,'GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1','GITHUB_JOB':'linux-desktop'}
        for name in r.FILES:
            p=self.source/name;p.write_bytes(name.encode());p.chmod(0o400)
        self.calls=[]
    def verify(self,root):
        self.calls.append(root)
        self.assertEqual((root/r.IMAGE).read_bytes(),r.IMAGE.encode())
        return 'a'*64,1024**3
    def test_same_job_single_use_rename_and_reverification(self):
        ino=(self.source/r.IMAGE).stat().st_ino
        self.assertTrue(r.publish(self.source,self.root,self.env,self.verify))
        self.assertEqual(r.consume(self.target,self.root,self.env,self.verify),('a'*64,1024**3))
        self.assertEqual((self.target/r.IMAGE).stat().st_ino,ino);self.assertEqual(self.calls,[self.source,self.target]);self.assertFalse((self.root/r.CACHE).exists())
        with self.assertRaises(OSError):r.consume(self.target,self.root,self.env,self.verify)
    def test_foreign_attempt_and_corrupt_image_held(self):
        r.publish(self.source,self.root,self.env,self.verify)
        with self.assertRaises(r.Held):r.consume(self.target,self.root,{**self.env,'GITHUB_RUN_ATTEMPT':'2'},self.verify)
        self.assertEqual(self.calls,[self.source])
        cache=self.root/r.CACHE;img=cache/r.IMAGE;img.chmod(0o600);img.write_bytes(b'corrupt');img.chmod(0o400)
        with self.assertRaises(AssertionError):r.consume(self.target,self.root,self.env,self.verify)
        self.assertFalse(cache.exists())
    def test_default_off_and_explicit_review_gate(self):
        from unittest.mock import patch
        with patch.dict(r.os.environ,{},clear=True):self.assertFalse(r.requested())
        with patch.dict(r.os.environ,{r.FLAG:"1"},clear=True),patch.object(r,"REUSE_REVIEWED",False):
            with self.assertRaises(r.Held):r.requested()
        with patch.dict(r.os.environ,{r.FLAG:"1"},clear=True):self.assertTrue(r.requested())
    def test_skip_cleanup_is_exact_same_job_only(self):
        r.publish(self.source,self.root,self.env,self.verify)
        with self.assertRaises(r.Held):r.discard(self.root,{**self.env,'GITHUB_SHA':'b'*40})
        self.assertTrue(r.discard(self.root,self.env));self.assertFalse(r.discard(self.root,self.env))
