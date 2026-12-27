import unittest
from scripts.b1_guest_suspend import gui_first_launch_observer as obs

class InventoryTests(unittest.TestCase):
    def row(self,payload):return 'test-123 [001] .... 1.123: '+payload+'\n'
    def raw(self,rows,entries=None,written=None):
        n=len(rows);return f'# entries-in-buffer/entries-written: {n if entries is None else entries}/{n if written is None else written}   #P:2\n'+''.join(map(self.row,rows))
    def test_known_shapes_exact_counts(self):
        raw=self.raw(['sys_socketpair(family: 1)','sys_socketpair -> 0x0','sys_enter_sendmsg: fd=4','sched_process_exit: comm=test pid=123'])
        counts,tasks=obs.parse_inventory(raw)
        self.assertEqual(counts['sys_enter_socketpair'],1)
        self.assertEqual(tasks[(123,'sys_exit_socketpair')],1)
        self.assertEqual(sum(counts.values()),4)
    def test_loss_missing_header_unknown_event_held(self):
        row='sys_enter_socket: family=2'
        for text in (self.raw([row],written=2),self.raw([row],entries=2),self.row(row),
                     self.raw([row,'unknown: data']),self.raw([]),self.raw([row])+self.raw([row])):
            with self.subTest(text=text),self.assertRaises(obs.trace.Held):obs.parse_inventory(text)

class SameRunGuestAdmissionTest(unittest.TestCase):
    def test_bad_observed_scope_before_provision(self):
        from unittest.mock import patch
        from scripts.b1_guest_suspend import gui_offline_guest as guest
        with (patch.object(guest,"guest_guard"),patch.object(guest,"mounted") as mount):
            with self.assertRaises(guest.Held):
                guest.run(*("a"*64,)*5,observed={"preview":"wrong"})
            mount.assert_not_called()

    def test_same_verified_candidate_reaches_observer_and_stays_held(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        from pathlib import Path
        from scripts.b1_guest_suspend import gui_offline_guest as guest
        scope={"preview":"a"*40,"tree":"b"*40,"driver_sha":"c"*64,"driver_size":100}
        candidate=object()
        witness={"state":"ordinary_storage_and_syscall_window_observed_routes_held","qualifies_product":False}
        with (patch.object(guest,"guest_guard"),patch.object(guest,"digest",return_value=("c"*64,100)),
              patch.object(guest,"mounted",return_value=nullcontext(Path("/synthetic"))),
              patch.object(guest,"verified_bundle",return_value=({}, {}, candidate, {}, "a"*64)),
              patch.object(guest,"install_offline") as install,
              patch.object(guest,"installed_identity") as identity,
              patch.object(guest,"launch_installed_first_use_observed",return_value=witness) as launch):
            out=guest.run(*("a"*64,)*5,observed=scope)
            self.assertEqual(out,witness)
            install.assert_called_once()
            identity.assert_called_once_with(candidate)
            launch.assert_called_once_with(candidate,**scope)
            launch.return_value={**witness,"qualifies_product":True}
            with self.assertRaises(guest.Held):
                guest.run(*("a"*64,)*5,observed=scope)

class DirectDomainTests(unittest.TestCase):
    binding={'driver_pid':50,'product_pids':[60,60]}
    def rows(self):
        return [(10,'sched_process_fork: comm=run pid=10 child_comm=run child_pid=50'),
                (50,'sched_process_exec: filename=/usr/bin/python3 pid=50 old_pid=50'),
                (50,'sched_process_fork: comm=python3 pid=50 child_comm=python3 child_pid=60'),
                (60,'sched_process_exec: filename=/usr/bin/productbrain pid=60 old_pid=60'),
                (60,'sys_socket(family: 2, type: 1, protocol: 0)'),(60,'sys_socket -> 0xfffffffffffffff3'),
                (60,'sched_process_fork: comm=productbrain pid=60 child_comm=productbrain child_pid=61'),
                (61,'sys_socket(family: a, type: 1, protocol: 0)'),(61,'sys_socket -> 0x4'),
                (61,'sched_process_exit: comm=worker pid=61 prio=120'),
                (60,'sched_process_exit: comm=productbrain pid=60 prio=120'),
                (10,'sched_process_fork: comm=run pid=10 child_comm=other child_pid=61'),
                (61,'sys_socket(family: 2, type: 1, protocol: 0)'),(61,'sys_socket -> 0x5'),
                (61,'sched_process_exit: comm=other pid=61 prio=120'),
                (50,'sched_process_fork: comm=python3 pid=50 child_comm=python3 child_pid=60'),
                (60,'sched_process_exec: filename=/usr/bin/productbrain pid=60 old_pid=60'),
                (60,'sys_socketpair(family: 1, type: 5, protocol: 0, usockvec: 1234)'),(60,'sys_socketpair -> 0x0'),
                (60,'sched_process_exit: comm=productbrain pid=60 prio=120'),
                (50,'sched_process_exit: comm=python3 pid=50 prio=120')]
    def raw(self,rows):
        return '# entries-in-buffer/entries-written: {0}/{0}   #P:2\n'.format(len(rows))+''.join(f'test-{pid} [001] .... 1.{i:06}: {payload}\n' for i,(pid,payload) in enumerate(rows))
    def test_driver_exact_pid_reuse_descendants_and_failed(self):
        report=obs.direct_socket_taxonomy(self.raw(self.rows()),self.binding)
        self.assertEqual(report['product_execs'],2);self.assertEqual(report['owned_task_generations'],3)
        self.assertEqual(report['attempts'],{'af_unix':1,'af_inet':1,'af_inet6':1,'other':0})
        self.assertEqual(report['failed_attempts'],{'af_unix':0,'af_inet':1,'af_inet6':0,'other':0})
        self.assertFalse(report['provider_trace_observed']);self.assertFalse(report['qualifies_product'])
    def test_direct_connect_pairs_owned_generations_not_broker_or_endpoint(self):
        rows=self.rows()
        first=[(60,'sys_connect(fd: 4, uservaddr: 1234, addrlen: 10)'),(60,'sys_connect -> 0x0')]
        worker=[(61,'sys_connect(fd: 4, uservaddr: 1234, addrlen: 10)'),(61,'sys_connect -> 0xffffffffffffff8d')]
        foreign=[(61,'sys_connect(fd: 4, uservaddr: 1234, addrlen: 10)'),(61,'sys_connect -> 0xffffffffffffff91')]
        seq=rows[:6]+first+rows[6:9]+worker+rows[9:14]+foreign+rows[14:]
        report=obs.direct_connect_inventory(self.raw(seq),self.binding)
        self.assertEqual((report['attempts'],report['returned_zero'],report['returned_negative'],report['async_or_interrupted']),(2,1,1,1))
        self.assertEqual(report['owned_task_generations'],3)
        self.assertFalse(report['endpoint_qualified']);self.assertFalse(report['delegated_qualified']);self.assertFalse(report['provider_trace_observed'])
        self.assertEqual(obs.direct_connect_inventory(self.raw(rows),self.binding)['attempts'],0)
        for bad in (rows[:6]+first[:1]+rows[6:],rows[:6]+first[1:]+rows[6:],
                    rows[:6]+[(60,'sys_connect -> 0x1')]+rows[6:],
                    rows[:6]+[(60,'sys_enter_connect: fd=4')]+rows[6:]):
            with self.assertRaises(obs.trace.Held):obs.direct_connect_inventory(self.raw(bad),self.binding)

    def test_missing_generation_terminal_and_unknown_grammar_held(self):
        rows=self.rows()
        for bad in (rows[:2]+rows[3:],rows[:9]+rows[10:],rows[:-2]+rows[-1:],
                    rows[:4]+[(60,'sys_enter_socket: family=2')]+rows[5:],
                    rows[:3]+[(60,'sched_process_exec: filename=/usr/bin/productbrain pid=60 old_pid=99')]+rows[4:]):
            with self.assertRaises(obs.trace.Held):obs.direct_socket_taxonomy(self.raw(bad),self.binding)
        with self.assertRaises(obs.trace.Held):obs.direct_socket_taxonomy(self.raw(rows),{'driver_pid':51,'product_pids':[60,60]})

class OptionalNegativeConnectTests(unittest.TestCase):
    def test_clean_held_does_not_change_independent_taxonomy(self):
        from unittest.mock import patch
        from scripts.b1_guest_suspend import negative_connect_control as neg
        with patch.object(neg,"clean_window") as cleanup,patch.object(neg,"run",side_effect=obs.trace.Held("failed")):
            self.assertEqual(obs.optional_negative_connect("/private"),neg.held())
            self.assertEqual(cleanup.call_count,2)
        positive={"state":"denied_loopback_connect_observed","stage":"none",**{key:True for key in neg.PROOF_FIELDS},
                  "provider_trace_observed":False,"qualifies_product":False}
        with patch.object(neg,"clean_window") as cleanup,patch.object(neg,"run",return_value=positive):
            self.assertEqual(obs.optional_negative_connect("/private"),positive)
            self.assertEqual(cleanup.call_count,2)

    def test_unconfirmed_child_or_window_cleanup_aborts(self):
        from unittest.mock import patch
        from scripts.b1_guest_suspend import negative_connect_control as neg
        with patch.object(neg,"clean_window"),patch.object(neg,"run",side_effect=neg.CleanupHeld("cleanup")):
            with self.assertRaises(neg.CleanupHeld):obs.optional_negative_connect("/private")
        with patch.object(neg,"clean_window",side_effect=[None,neg.CleanupHeld("filter")]),patch.object(neg,"run",side_effect=obs.trace.Held("failed")):
            with self.assertRaises(neg.CleanupHeld):obs.optional_negative_connect("/private")
        # Exact existing event inventory includes every independent parser
        # boundary; no app events or marker were added or removed.
        for op in ("socket","bind","connect","close"):
            for part in ("enter","exit"):self.assertIn("sys_"+part+"_"+op,obs.NAMES)
        self.assertIn("sched_process_exit",obs.NAMES)
