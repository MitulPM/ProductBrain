import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import unittest
from engine.python.owner_active_admission import active_step,AdmissionHeld,_boot,_observe_priority


class ActualActiveAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.root=tempfile.TemporaryDirectory();self.addCleanup(self.root.cleanup)
        try:self.listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        except PermissionError:
            if os.environ.get('GITHUB_ACTIONS')=='true':raise
            self.skipTest('Actual private listener blocked by executor policy')
        self.addCleanup(self.listener.close)
        self.listener.bind(str(Path(self.root.name)/'owner.sock'));self.listener.listen(8);self.listener.setblocking(False)
        self.native,self.sender=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.addCleanup(self.native.close);self.addCleanup(self.sender.close)
        self.parent,self.lease=os.pipe()
        self.addCleanup(os.close,self.parent);self.addCleanup(os.close,self.lease)
        self.peer=os.pidfd_open(os.getpid());self.addCleanup(os.close,self.peer)
    def step(self,deadline=None,peer=None):
        return active_step(self.parent,self.native.fileno(),self.peer if peer is None else peer,self.listener,deadline)
    def ordinary(self):
        client=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(client.close)
        client.settimeout(1);client.connect(str(Path(self.root.name)/'owner.sock'));return client
    def test_incomplete_ordinary_frame_never_blocks_or_dispatches(self):
        client=self.ordinary();client.sendall(b'{"operation":')
        start=time.monotonic();row=self.step();self.assertLess(time.monotonic()-start,.25)
        self.assertTrue(row.ordinary_refused);self.assertFalse(row.urgent)
        try:self.assertEqual(client.recv(1),b'')
        except ConnectionResetError:pass
    def test_native_and_expiry_priority_over_actual_queued_client(self):
        client=self.ordinary();self.sender.send(b'native')
        row=self.step(_boot()-0.001)
        self.assertTrue(row.authority_due and row.native_ready);self.assertFalse(row.ordinary_refused)
        self.assertEqual(self.native.recv(16),b'native')
        self.assertTrue(self.step().ordinary_refused);self.assertEqual(client.recv(1),b'')
    def test_parent_readability_and_native_loss_priority(self):
        self.ordinary();os.write(self.lease,b'terminate');self.sender.close()
        row=self.step();self.assertTrue(row.parent_end and row.native_lost);self.assertFalse(row.ordinary_refused)
    def test_actual_peer_pidfd_terminal_and_deadline(self):
        child=subprocess.Popen(['/bin/true']);peer=os.pidfd_open(child.pid);self.addCleanup(os.close,peer);child.wait(2)
        self.ordinary();row=self.step(peer=peer);self.assertTrue(row.native_lost);self.assertFalse(row.ordinary_refused)
        row=self.step(_boot()+.050);self.assertTrue(row.ordinary_refused)
        deadline=_boot()+.008;row=self.step(deadline);self.assertTrue(row.authority_due)
    def test_invalid_active_boundary_refused(self):
        self.listener.setblocking(True)
        with self.assertRaises(AdmissionHeld):self.step()
        self.listener.setblocking(False)
        for value in (True,float('nan'),-1):
            with self.assertRaises(AdmissionHeld):self.step(value)
        with self.assertRaises(AdmissionHeld):active_step(self.parent,self.parent,self.peer,self.listener,None)


class ActualPriorityPollTests(unittest.TestCase):
    def test_actual_native_socketpair_and_ordinary_pipe_priority(self):
        native,peer=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        parent,lease=os.pipe();ordinary,request=os.pipe();pidfd=os.pidfd_open(os.getpid())
        try:
            descriptors=(parent,native.fileno(),pidfd,ordinary)
            os.write(request,b'partial ordinary request');peer.send(b'native');deadline=_boot()-0.001
            result,ordinary_mask=_observe_priority(descriptors,deadline,0)
            self.assertTrue(result.native_ready and result.authority_due and ordinary_mask)
            self.assertEqual(native.recv(32),b'native')
            self.assertEqual(os.read(ordinary,32),b'partial ordinary request')
            result,_=_observe_priority(descriptors,_boot()+.008,25)
            self.assertTrue(result.authority_due)
            os.write(lease,b'end');peer.close();result,_=_observe_priority(descriptors,None,0)
            self.assertTrue(result.parent_end and result.native_lost);self.assertFalse(result.native_ready)
        finally:
            native.close();peer.close()
            for fd in (parent,lease,ordinary,request,pidfd):os.close(fd)
    def test_actual_dead_peer_pidfd_not_ordinary_admission(self):
        child=subprocess.Popen(['/bin/true']);pidfd=os.pidfd_open(child.pid);child.wait(2)
        parent,lease=os.pipe();ordinary,request=os.pipe();native,peer=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        try:
            os.write(request,b'ordinary');peer.send(b'not live')
            result,ready=_observe_priority((parent,native.fileno(),pidfd,ordinary),None,0)
            self.assertTrue(result.native_lost and ready);self.assertFalse(result.native_ready)
        finally:
            native.close();peer.close()
            for fd in (parent,lease,ordinary,request,pidfd):os.close(fd)
