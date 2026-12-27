import json,os,socket,sqlite3,unittest
from scripts import protected_recipient_authority as p

class AuthorityTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        try:self.a,self.b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        except OSError as exc:self.db.close();self.skipTest('synthetic Unix peer unavailable')
        self.addCleanup(self.db.close);self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        try:self.peer=p.Peer(self.a,p.ExpectedPeer(os.getpid(),os.getuid(),os.getgid(),p.identity(os.getpid())))
        except (OSError,p.Denied):self.skipTest('synthetic peer identity unavailable')
        self.addCleanup(self.peer.close);self.now=10
        self.auth=p.SyntheticAuthority(self.db,'inc','synthetic-peer','product','kept#text',self.peer,now=lambda:self.now)
        self.request={'operation':'read_evidence','product':'product','reference':'kept#text','fields':['bytes','reference']}
        self.auth.issue_synthetic(5);self.fetches=0
    def fetch(self,product,ref):
        self.fetches+=1;return {'reference':ref,'bytes':'c2VsZWN0ZWQ=','caption':'private'}
    def no_reply(self):
        self.b.setblocking(False)
        with self.assertRaises(BlockingIOError):self.b.recv(16384)
    def send(self,value):self.b.send(json.dumps(value).encode())
    def test_exact_real_credentialed_seqpacket(self):
        self.send(self.request);self.assertTrue(self.auth.once(self.fetch));self.assertEqual(self.fetches,1)
        self.assertEqual(json.loads(self.b.recv(16384)),{'state':'passage','passage':{'reference':'kept#text','bytes':'c2VsZWN0ZWQ='}})
    def test_wrong_scope_and_queue_revoke_never_fetch(self):
        self.send({**self.request,'product':'foreign'});self.assertFalse(self.auth.once(self.fetch));self.no_reply()
        lease=self.auth.prepare(self.request);self.auth.revoke()
        with self.assertRaises(p.Denied):self.auth.fetch(lease,self.fetch)
        self.assertEqual(self.fetches,0)
    def test_inflight_revoke_and_expiry_deny_release(self):
        lease=self.auth.prepare(self.request);result=self.auth.fetch(lease,self.fetch);self.auth.revoke()
        with self.assertRaises(p.Denied):self.auth.deliver(lease,result)
        self.no_reply();self.assertEqual(self.fetches,1)
    def test_expiry_no_fetch(self):
        self.now=15;self.send(self.request);self.assertFalse(self.auth.once(self.fetch));self.no_reply();self.assertEqual(self.fetches,0)
    def test_wrong_expected_credentials(self):
        with self.assertRaises(p.Denied):p.Peer(self.a,p.ExpectedPeer(os.getpid(),os.getuid()+1,os.getgid(),p.identity(os.getpid())))
    def test_inherited_descriptor_other_sender_is_denied(self):
        pid=os.fork()
        if pid==0:
            try:self.b.send(json.dumps(self.request).encode());os._exit(0)
            except BaseException:os._exit(1)
        _,status=os.waitpid(pid,0);self.assertEqual(status,0)
        self.assertFalse(self.auth.once(self.fetch));self.no_reply();self.assertEqual(self.fetches,0)
    def test_unexpected_rights_denied(self):
        import struct
        fd=os.open('/dev/null',os.O_RDONLY)
        try:self.b.sendmsg([json.dumps(self.request).encode()],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,struct.pack('i',fd))])
        finally:os.close(fd)
        self.assertFalse(self.auth.once(self.fetch));self.no_reply();self.assertEqual(self.fetches,0)
    def test_durable_revocation_and_new_incarnation_refuses_old_authority(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/'owned.sqlite3';file.touch(mode=0o600)
            db=sqlite3.connect(file,isolation_level=None)
            try:
                auth=p.SyntheticAuthority(db,'old-inc','synthetic-peer','product','kept#text',self.peer,now=lambda:self.now)
                ident=auth.issue_synthetic();lease=auth.prepare(self.request);token=auth.grant['token'];auth.revoke()
            finally:db.close()
            db=sqlite3.connect(file,isolation_level=None)
            try:
                self.assertEqual(db.execute('SELECT generation,revoked FROM local_grants WHERE grant_id=?',(ident,)).fetchone(),(2,1))
                self.assertNotIn(token,' '.join(db.iterdump()))
                new=p.GrantStore(db,'new-inc',object(),now=lambda:self.now)
                with self.assertRaises(p.Denied):new.require_current(lease)
            finally:db.close()
