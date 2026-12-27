import os
import socket
import subprocess
import sys
import unittest
from engine.python.owner_metadata_channel import NativeOwnerChannel
from engine.python.owner_metadata_events import Held, MAX_FRAME, canonical
try:
    from . import test_owner_metadata_events as existing
except ImportError:
    import test_owner_metadata_events as existing


@unittest.skipUnless(hasattr(os,"pidfd_open") and hasattr(socket,"SCM_CREDENTIALS") and hasattr(socket,"SO_PASSCRED") and hasattr(socket,"MSG_CMSG_CLOEXEC"),"Linux credentialed lifecycle transport required")
class ChannelTests(unittest.TestCase):
    setUp=existing.NativeEventTests.setUp
    cleanup_worker=existing.NativeEventTests.cleanup_worker
    dispatch=existing.NativeEventTests.dispatch
    bind=existing.NativeEventTests.bind
    # Reuse actual reducer/runtime setup with synthetic blocked worker;
    # existing actual tmpfs test independently covers real Discovery scope.
    def exchange(self, raw, expected_pid=True, with_rights=False):
        bridge=self.bind();self.dispatch()
        owner,peer=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        # SO_PASSCRED must be on before the trusted peer sends. The inherited
        # peer is a real distinct process, not socketpair creation-time creds.
        owner.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        code=('import socket,sys,os,array; s=socket.socket(fileno=int(sys.argv[1])); '
              'fd=os.open("/dev/null",os.O_RDONLY|os.O_CLOEXEC); '
              's.sendmsg([bytes.fromhex(sys.argv[2])],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array("i",[fd]))]); '
              'os.close(fd); print(s.recv(1024).decode(),flush=True)') if with_rights else (
              'import socket,sys; s=socket.socket(fileno=int(sys.argv[1])); s.send(bytes.fromhex(sys.argv[2])); print(s.recv(1024).decode(),flush=True)')
        child=subprocess.Popen([sys.executable,'-c',code,str(peer.fileno()),raw.hex()],pass_fds=(peer.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        peer.close()
        self.addCleanup(lambda: child.communicate(timeout=2))
        self.addCleanup(lambda: child.kill() if child.poll() is None else None)
        channel=NativeOwnerChannel(owner,child.pid if expected_pid else os.getpid(),bridge)
        self.addCleanup(channel.close)
        import select
        self.assertTrue(select.select([owner],[],[],2)[0])
        return channel,child

    def test_real_peer_pending_is_not_terminal(self):
        raw=canonical({'version':1,'workspace':'a:b','incarnation':'c'*32,'lease':'d'*32,'epoch':7,
                       'sequence':1,'event':'prepare_sleep','nonce':'a'*32,'previous':None})
        channel,child=self.exchange(raw)
        self.assertTrue(channel.step());out,_=child.communicate(timeout=2)
        self.assertIn(b'"state":"pending"',out)
        self.assertFalse(self.runtime.inhibitor_releasable(self.native))
        self.assertTrue(self.root.invalid)
        with self.assertRaises(Held):channel.step()
        self.assertTrue(channel.closed)

    def test_foreign_process_cannot_fence_with_ack(self):
        raw=canonical({'version':1,'workspace':'a:b','incarnation':'c'*32,'lease':'d'*32,'epoch':7,
                       'sequence':1,'event':'prepare_sleep','nonce':'a'*32,'previous':None})
        channel,child=self.exchange(raw,False)
        with self.assertRaises(Held):channel.step()
        self.assertTrue(channel.closed)
        out,_=child.communicate(timeout=2)
        self.assertNotIn(b'quiescent',out)
        self.assertTrue(self.root.invalid)


    def test_received_rights_are_closed_and_never_acknowledged(self):
        raw=canonical({'version':1,'workspace':'a:b','incarnation':'c'*32,'lease':'d'*32,'epoch':7,
                       'sequence':1,'event':'prepare_sleep','nonce':'a'*32,'previous':None})
        channel,child=self.exchange(raw,with_rights=True)
        before=len(os.listdir('/proc/self/fd'))
        with self.assertRaises(Held):channel.step()
        # The owner channel + pidfd closed; the newly received third-party
        # descriptor must not remain in the owner process.
        self.assertEqual(len(os.listdir('/proc/self/fd')),before-2)
        self.assertTrue(channel.closed);self.assertTrue(self.root.invalid)
        out,_=child.communicate(timeout=2)
        self.assertNotIn(b'quiescent',out)

    def test_truncated_frame_fences_without_ack(self):
        channel,child=self.exchange(b'x'*(MAX_FRAME+128))
        with self.assertRaises(Held):channel.step()
        self.assertTrue(channel.closed);self.assertTrue(self.root.invalid)
        out,_=child.communicate(timeout=2)
        self.assertNotIn(b'quiescent',out)
