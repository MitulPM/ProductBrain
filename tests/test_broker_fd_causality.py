"""Synthetic parser and projection regressions only; never launch strace or VM."""
from copy import deepcopy
from unittest import TestCase
from scripts.b1_guest_suspend import broker_fd_causality as fd


class FiniteFDCausalityTests(TestCase):
    receipt={"controller_pid":10,"daemon_pid":11,"client_pid":12,"service_pid":13,"objects":[[100,101],[102,103]],"monitor_inode":402}

    def fixture(self):
        # Invented trace grammar fixture, not observed host output.
        done="+++ exited with 0 +++"
        def leg(direction,first,second,obj,peer):
            return (f'{direction}(5<UNIX-STREAM:[{first}->{second}]>, {{msg_control=[{{cmsg_len=20, cmsg_level=SOL_SOCKET, '
                    f'cmsg_type=SCM_RIGHTS, cmsg_data=[7<UNIX:[{obj}->{peer}]>]}}], msg_flags=0}}, 0) = 8')
        rows={10:["clone(flags=SIGCHLD) = 11","clone(flags=SIGCHLD) = 12"],11:["clone(flags=SIGCHLD) = 13"],12:[],13:[]}
        for obj,peer in self.receipt["objects"]:
            rows[12].append(leg("sendmsg",201,202,obj,peer))
            rows[11].extend((leg("recvmsg",202,201,obj,peer),leg("sendmsg",301,302,obj,peer),
                             leg("sendmsg",401,402,obj,peer)))
            rows[10].extend((leg("recvmsg",402,401,obj,peer),f"close(7<UNIX:[{obj}->{peer}]>) = 0"))
            rows[13].extend((leg("recvmsg",302,301,obj,peer),f'write(7<UNIX:[{obj}->{peer}]>, "s"..., 20) = 20'))
        rows[10].append(done)
        rows[11].append("+++ killed by SIGTERM +++")
        rows[12].append(done);rows[13].append(done)
        return {pid:("\n".join(lines)+"\n").encode() for pid,lines in rows.items()}

    def test_two_actual_shape_canaries_require_every_leg_and_object(self):
        self.assertTrue(fd.correlate(self.fixture(),self.receipt))
        for pid,old,new in ((11,b"202->201",b"202->999"),(13,b"100->101",b"100->105"),
                            (13,b"= 20",b"= 19"),(11,b"SCM_RIGHTS",b"SCM_CREDENTIALS"),
                            (12,b"msg_flags=0",b"msg_flags=MSG_CTRUNC"),(13,b"+++ exited with 0 +++",b"+++ killed by SIGKILL +++")):
            bad=self.fixture();bad[pid]=bad[pid].replace(old,new,1)
            with self.subTest(pid=pid,old=old),self.assertRaises(fd.Held):fd.correlate(bad,self.receipt)
        bad=self.fixture();bad[10]=bad[10].replace(b"+++ exited",b"clone(flags=SIGCHLD) = 99\n+++ exited")
        with self.assertRaises(fd.Held):fd.correlate(bad,self.receipt)
        bad=self.fixture();bad[11]=bad[11].replace(b"cmsg_len=20",b"cmsg_len=24",1)
        with self.assertRaises(fd.Held):fd.correlate(bad,self.receipt)

    def test_exact_monitor_copy_is_accounted_not_ignored(self):
        self.assertTrue(fd.correlate(self.fixture(),self.receipt))
        for old,new in ((b"close(7<UNIX:[100->101]>) = 0",b"close(7<UNIX:[100]>) = 0"),):
            good=self.fixture();good[10]=good[10].replace(old,new,1)
            self.assertTrue(fd.correlate(good,self.receipt))
        for old,new,reason in (
            (b"close(7<UNIX:[100->101]>) = 0",b"close(8<UNIX:[100->101]>) = 0","fd_monitor_close"),
            (b"close(7<UNIX:[100->101]>) = 0",b"close(7<UNIX:[100->777]>) = 0","fd_monitor_close"),
            (b"close(7<UNIX:[100->101]>) = 0",b"write(7<UNIX:[100->101]>, x, 1) = 1","fd_monitor_use"),
            (b"close(7<UNIX:[100->101]>) = 0",b"","fd_monitor_close"),
        ):
            bad=self.fixture();bad[10]=bad[10].replace(old,new,1)
            with self.assertRaises(fd.CorrelationHeld) as caught:fd.correlate(bad,self.receipt)
            self.assertEqual(caught.exception.stage,reason)
        bad=self.fixture();bad[11]=bad[11].replace(b"401->402",b"401->999",1)
        with self.assertRaises(fd.CorrelationHeld) as caught:fd.correlate(bad,self.receipt)
        self.assertEqual(caught.exception.stage,"fd_reciprocal")

    def test_monitor_exact_protective_cloexec_pair_only(self):
        original=b"close(7<UNIX:[100->101]>) = 0"
        get=b"fcntl(7<UNIX:[100->101]>, F_GETFD) = 0x1 (flags FD_CLOEXEC)"
        setfd=b"fcntl(7<UNIX:[100->101]>, F_SETFD, FD_CLOEXEC) = 0"
        def trace(*ops):
            value=self.fixture();value[10]=value[10].replace(original,b"\n".join((*ops,original)),1);return value
        self.assertTrue(fd.correlate(trace(get,setfd),self.receipt))
        self.assertTrue(fd.correlate(trace(get.replace(b"0x1 (flags FD_CLOEXEC)",b"0"),setfd),self.receipt))
        for ops,reason in (
            ((get,),"fd_monitor_fcntl"),((setfd,),"fd_monitor_fcntl"),
            ((get,get,setfd),"fd_monitor_fcntl"),((get,setfd,setfd),"fd_monitor_fcntl"),
            ((get,setfd.replace(b"FD_CLOEXEC",b"0")),"fd_monitor_fcntl"),
            ((get,setfd.replace(b"= 0",b"= -1 EBADF")),"fd_monitor_fcntl"),
            ((get.replace(b"7<UNIX",b"8<UNIX"),setfd),"fd_monitor_fcntl"),
            ((get.replace(b"100->101",b"100->999"),setfd),"fd_monitor_fcntl"),
            ((b"fcntl(7<UNIX:[100->101]>, F_DUPFD_CLOEXEC, 3) = 8<UNIX:[100->101]>",),"fd_monitor_duplicate"),
            ((b"dup2(99, 7) = 7",),"fd_monitor_duplicate"),
            ((b"fcntl(7, F_GETFD) = 0x1 (flags FD_CLOEXEC)",),"fd_monitor_unannotated"),
            ((b"write(7<UNIX:[100->101]>, x, 1) = 1",),"fd_monitor_use"),
        ):
            with self.subTest(reason=reason,ops=ops),self.assertRaises(fd.CorrelationHeld) as caught:
                fd.correlate(trace(*ops),self.receipt)
            self.assertEqual(caught.exception.stage,reason)

    def test_unfinished_resumed_and_missing_terminal_held(self):
        self.assertEqual(fd.joined_lines(b'sendmsg(3, <unfinished ...>\n<... sendmsg resumed>{}, 0) = 1\n+++ exited with 0 +++\n')[0],
                         'sendmsg(3,{}, 0) = 1')
        for raw in (b'<... recvmsg resumed>{}, 0) = 1\n+++ exited with 0 +++\n',
                    b'sendmsg(3, <unfinished ...>\n<... recvmsg resumed>{}, 0) = 1\n+++ exited with 0 +++\n',
                    b'write(3,"s",1) = 1\n'):
            with self.assertRaises(fd.Held):fd.joined_lines(raw)

    def test_monitor_canary_message_use_refused_before_zero_control_or_failure(self):
        old=b"close(7<UNIX:[100->101]>) = 0"
        for x in (
            b"recvmsg(7<UNIX:[100->101]>, {msg_control=NULL, msg_controllen=0, msg_flags=0}, 0) = 8",
            b"sendmsg(7<UNIX:[100->101]>, {}, 0) = -1 EPIPE (Broken pipe)",
            b"recvmsg(7, {msg_control=NULL, msg_controllen=0, msg_flags=0}, 0) = 8",
        ):
            bad=self.fixture();bad[10]=bad[10].replace(old,x+b"\n"+old,1)
            with self.subTest(x=x),self.assertRaises(fd.CorrelationHeld) as caught:
                fd.correlate(bad,self.receipt)
            self.assertEqual(caught.exception.stage,"fd_monitor_use")

    def test_private_receipt_strict_and_not_product_acceptance(self):
        exact={**fd.CONTROL,"private_trace_receipt":deepcopy(self.receipt)}
        self.assertEqual(fd.private_receipt(exact),self.receipt)
        for bad in ({**exact,"qualifies_product":True},{**exact,"private_trace_receipt":{**self.receipt,"objects":[[1,2],[1,3]]}},
                    {**exact,"private_trace_receipt":{**self.receipt,"service_pid":12}},
                    {**exact,"private_trace_receipt":{**self.receipt,"monitor_inode":100}}):
            with self.assertRaises(fd.Held):fd.private_receipt(bad)


    def test_extra_unresolved_control_or_mid_file_terminal_is_held(self):
        for line in (b'sendmsg(5, {msg_control=0x1234, msg_controllen=24}, 0) = 8',
                     b'recvmsg(5, {msg_control=..., msg_controllen=24}, 0) = 8',
                     b'sendmmsg(5, [], 1, 0) = 1',
                     b'+++ exited with 0 +++'):
            bad=self.fixture()
            bad[12]=bad[12].replace(b"+++ exited with 0 +++",line+b"\n+++ exited with 0 +++")
            with self.subTest(line=line),self.assertRaises(fd.Held):fd.correlate(bad,self.receipt)
        good=self.fixture()
        good[12]=good[12].replace(b"+++ exited with 0 +++",b"recvmsg(5, {msg_control=NULL, msg_controllen=0, msg_flags=0}, 0) = 8\n+++ exited with 0 +++")
        self.assertTrue(fd.correlate(good,self.receipt))

    def test_fixed_correlation_failure_reasons_preserve_strict_gate(self):
        cases=(
            (13,b"+++ exited with 0 +++",b"+++ killed by SIGKILL +++","fd_role_terminal"),
            (10,b"+++ exited",b"clone(flags=SIGCHLD) = 99\n+++ exited","fd_lineage"),
            (12,b"msg_flags=0",b"msg_flags=MSG_CTRUNC","fd_truncated"),
            (11,b"cmsg_len=20",b"cmsg_len=24","fd_rights_shape"),
            (13,b"100->101",b"100->105","fd_unexpected_object"),
            (13,b"= 20",b"= 19","fd_service_write_count"),
            (11,b"202->201",b"202->999","fd_reciprocal"),
            (12,b"5<UNIX-STREAM:[201->202]>",b"5<UNIX:[201]>","fd_stream_annotation"),
        )
        for pid,old,new,reason in cases:
            bad=self.fixture();self.assertIn(old,bad[pid]);bad[pid]=bad[pid].replace(old,new,1)
            with self.subTest(reason=reason),self.assertRaises(fd.CorrelationHeld) as caught:
                fd.correlate(bad,self.receipt)
            self.assertEqual(caught.exception.stage,reason);self.assertIn(reason,fd.STAGES)
        bad=self.fixture()
        extra=next(x for x in bad[11].splitlines() if x.startswith(b"recvmsg"))
        bad[10]=bad[10].replace(b"+++ exited with 0 +++",extra+b"\n+++ exited with 0 +++")
        with self.assertRaises(fd.CorrelationHeld) as caught:fd.correlate(bad,self.receipt)
        self.assertEqual(caught.exception.stage,"fd_monitor_copy")
        self.assertEqual(fd.CorrelationHeld("private-value").stage,"fd_correlation")

    def test_fixed_frame_and_ancillary_reasons(self):
        for raw,reason in ((b"no newline","fd_frame"),(b"\xff\n","fd_ascii"),
                           (b"<... recvmsg resumed>{}, 0) = 1\n","fd_resume"),
                           (b"write(3,1,1) = 1\n","fd_terminal")):
            with self.subTest(reason=reason),self.assertRaises(fd.CorrelationHeld) as caught:fd.joined_lines(raw)
            self.assertEqual(caught.exception.stage,reason)
        for syscall,reason in (
            (b"sendmsg(5, {msg_control=..., msg_controllen=24}, 0) = 8","fd_control_unknown"),
            (b"sendmmsg(5, [], 1, 0) = 1","fd_mmsg"),
            (b"sendmsg(5, {}, 0) = ?","fd_return_shape"),
            (b"sendmsg(5, {}, 0) = 1","fd_zero_fields"),
        ):
            bad=self.fixture();bad[12]=bad[12].replace(b"+++ exited with 0 +++",syscall+b"\n+++ exited with 0 +++")
            with self.subTest(reason=reason),self.assertRaises(fd.CorrelationHeld) as caught:fd.correlate(bad,self.receipt)
            self.assertEqual(caught.exception.stage,reason)

    def test_traced_control_hold_is_fixed_and_never_a_success_receipt(self):
        import json
        for stage in fd.CONTROL_STAGES:
            row={"state":"held","stage":stage,"service_stage":"none"}
            with self.assertRaises(fd.ControlHeld) as caught:
                fd.traced_control_result(json.dumps(row).encode())
            self.assertEqual(caught.exception.stage,"control_"+stage)
            self.assertIn(caught.exception.stage,fd.STAGES)
        for row in (
            {"state":"held","stage":"private-value","service_stage":"none"},
            {"state":"held","stage":"cleanup","service_stage":"private-value"},
            {"state":"held","stage":"cleanup","service_stage":"none","raw":"private"},
            {"state":"held","stage":[],"service_stage":"none"},
        ):
            with self.assertRaises(fd.Held) as caught:
                fd.traced_control_result(json.dumps(row).encode())
            self.assertNotIsInstance(caught.exception,fd.ControlHeld)
        with self.assertRaises(fd.Held):
            fd.traced_control_result(b'{"state":"held","stage":"cleanup","stage":"unknown","service_stage":"none"}')
        exact={**fd.CONTROL,"private_trace_receipt":deepcopy(self.receipt)}
        self.assertEqual(fd.traced_control_result(json.dumps(exact).encode()),self.receipt)

    def test_strace_v68_explicit_omitted_zero_control_only(self):
        # Decoder grammar from strace v6.8 src/msghdr.c and tests/recvmsg.c;
        # synthetic parser assertion, not an actual observed trace line.
        sample='sendmsg(5<UNIX:[201->202]>, {msg_name=NULL, msg_namelen=0, msg_iov=[{iov_base="s"..., iov_len=20}], msg_iovlen=1, msg_controllen=0, msg_flags=0}, 0) = 20'
        self.assertTrue(fd.omitted_zero_control(sample))
        self.assertTrue(fd.omitted_zero_control(sample.replace("sendmsg","recvmsg").replace("}, 0)","}, MSG_DONTWAIT)")))
        # Linux v6.8 net/socket.c preserves the requested MSG_CMSG_CLOEXEC
        # bit in returned recvmsg.msg_flags. The actual local syscall witness
        # below confirms kernel behavior; these strings are synthetic parser tests.
        received=sample.replace("sendmsg","recvmsg").replace("msg_flags=0","msg_flags=MSG_CMSG_CLOEXEC").replace("}, 0)","}, MSG_DONTWAIT|MSG_CMSG_CLOEXEC)")
        self.assertTrue(fd.omitted_zero_control(received))
        self.assertFalse(fd.omitted_zero_control(received.replace("recvmsg","sendmsg")))
        self.assertFalse(fd.omitted_zero_control(received.replace("MSG_DONTWAIT|MSG_CMSG_CLOEXEC)","MSG_DONTWAIT)")))
        self.assertEqual(fd.zero_control_stage(received.replace("recvmsg","sendmsg")),"fd_zero_flags")
        good=self.fixture()
        good[12]=good[12].replace(b"+++ exited with 0 +++",sample.encode()+b"\n+++ exited with 0 +++")
        self.assertTrue(fd.correlate(good,self.receipt))
        for bad in (sample.replace("msg_controllen=0","msg_controllen=24"),
                    sample.replace(", msg_controllen=0",""),
                    sample.replace("msg_iov=[{iov_base=\"s\"..., iov_len=20}]","msg_iov=0x123"),
                    sample.replace("msg_flags=0","msg_flags=MSG_CTRUNC"),
                    sample.replace("msg_flags=0","msg_flags=0, msg_flags=0"),
                    sample.replace("}, 0)","}, MSG_PEEK)"),
                    sample.replace("}, 0)","}, MSG_DONTWAIT|MSG_DONTWAIT)"),
                    sample.replace("msg_controllen=0","msg_control=0x1234, msg_controllen=0")):
            with self.subTest(bad=bad):
                self.assertFalse(fd.omitted_zero_control(bad))
                trace=self.fixture();trace[12]=trace[12].replace(b"+++ exited with 0 +++",bad.encode()+b"\n+++ exited with 0 +++")
                with self.assertRaises(fd.Held):fd.correlate(trace,self.receipt)

    def test_actual_local_zero_control_recv_preserves_cloexec_flag(self):
        import socket
        try:a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        except OSError:self.skipTest("Synthetic Unix socketpair unavailable")
        with a,b:
            a.settimeout(1);b.settimeout(1)
            self.assertEqual(a.send(b"x"),1)
            data,ancillary,flags,_=b.recvmsg(8,0,socket.MSG_CMSG_CLOEXEC)
            self.assertEqual(data,b"x")
            self.assertEqual(ancillary,[])
            self.assertEqual(flags,socket.MSG_CMSG_CLOEXEC)
