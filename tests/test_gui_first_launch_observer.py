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
                guest.run(*("a"*64,)*4,observed={"preview":"wrong"})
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
              patch.object(guest,"verified_bundle",return_value=({}, {}, candidate, {})),
              patch.object(guest,"install_offline") as install,
              patch.object(guest,"installed_identity") as identity,
              patch.object(guest,"launch_installed_first_use_observed",return_value=witness) as launch):
            out=guest.run(*("a"*64,)*4,observed=scope)
            self.assertEqual(out,witness)
            install.assert_called_once()
            identity.assert_called_once_with(candidate)
            launch.assert_called_once_with(candidate,**scope)
            launch.return_value={**witness,"qualifies_product":True}
            with self.assertRaises(guest.Held):
                guest.run(*("a"*64,)*4,observed=scope)
