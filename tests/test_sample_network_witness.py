"""Synthetic parser contract, not evidence that an installed app was traced."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.sample_network_witness import inspect, _private_bus, failure_category


class SampleTraceParserTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.trace = Path(temporary.name)/"trace"

    def check(self, calls, *, positive=False, expected=False, destinations=None):
        self.trace.write_text(calls, encoding="ascii")
        self.assertIs(inspect(self.trace,19,positive=positive,destinations=destinations),expected)

    def test_positive_control_and_internet_families(self):
        for family in ("AF_INET","AF_INET6"):
            self.check(f'19 socket({family}, SOCK_STREAM, 0) = 3\n19 +++ exited with 0 +++\n')
        control = ('19 socket(AF_INET, SOCK_STREAM, 0) = 3\n'
                   '19 connect(3, {sa_family=AF_INET, sin_port=htons(1), sin_addr=inet_addr("127.0.0.1")}, 16) = -1 ECONNREFUSED (Connection refused)\n'
                   '19 +++ exited with 0 +++\n')
        self.check(control,positive=True,expected=True)
        self.check(control)
        self.check(control.replace("127.0.0.1","127.0.0.2"),positive=True)
        self.check(control.replace("+++ exited with 0 +++",""),positive=True)

    def test_complete_socket_tree_and_resumed_calls(self):
        self.check(
            '19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
            '19 connect(3, {sa_family=AF_UNIX, sun_path=""}, 8 <unfinished ...>\n'
            '20 socketpair(AF_UNIX, SOCK_STREAM, 0, [3, 4]) = 0\n'
            '19 <... connect resumed>) = 0\n'
            '20 +++ exited with 0 +++\n'
            '19 +++ exited with 0 +++\n',expected=True)

    def test_unsupported_unknown_opaque_or_truncated(self):
        prefix='19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
        for record in (
            '19 socket(0x32, SOCK_STREAM, 0) = -1 EINVAL (Invalid argument)',
            '19 socket(AF_UNKNOWN, SOCK_STREAM, 0) = -1 EINVAL (Invalid argument)',
            '19 socket(AF_PACKET, SOCK_RAW, 0) = -1 EPERM (Operation not permitted)',
            '19 connect(3, {sa_family=0x20}, 16) = -1 EINVAL (Invalid argument)',
            '19 connect(3, 0xff, 16) = -1 EFAULT (Bad address)',
            '19 sendto(3, "", 0, 0, 0xff, 16) = -1 EFAULT (Bad address)',
            '19 sendmsg(3, {msg_name=0xff, msg_namelen=16}, 0) = -1 EFAULT (Bad address)',
            '19 sendmmsg(3, [{...}], 1, 0) = 1',
            '19 connect(3, {sa_family=AF_UNIX',
            '19 connect(3, 0xff, 16 <unfinished ...>',
            '19 <... connect resumed>) = 0',
            '19 io_uring_setup(12, 0xff) = -1 EPERM (Operation not permitted)',
            '19 io_uring_enter(3, 2, 1, 0, NULL, 0) = 0',
            '20 socket(AF_UNIX, SOCK_STREAM, 0) = 4',
        ):
            with self.subTest(record=record):
                self.check(prefix+record+'\n19 +++ exited with 0 +++\n')

    def test_missing_record_or_root_exit(self):
        self.assertFalse(inspect(self.trace,19))
        self.check("")
        self.check("19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n")
        self.check("20 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n20 +++ exited with 0 +++\n")
        self.check("19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n19 +++ exited with 1 +++\n")
        self.check("19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n19 +++ exited with 0 +++")
        self.check("20 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n20 +++ exited with 0 +++\n19 +++ exited with 0 +++\n")

    def test_unix_destinations_must_be_exact_private_ui_or_owner(self):
        scope = (frozenset(("/tmp/dbus-test", "@/tmp/.X11-unix/X99")), "/tmp/pb run/productbrain")
        prefix = '19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
        suffix = '\n19 +++ exited with 0 +++\n'
        for address in ('sun_path="/tmp/dbus-test"', 'sun_path=@"/tmp/.X11-unix/X99"',
                        'sun_path="/tmp/pb run/productbrain/'+'a'*32+'.sock"'):
            self.check(prefix+'19 connect(3, {sa_family=AF_UNIX, '+address+'}, 99) = 0'+suffix,
                       destinations=scope,expected=True)
        for address in ('sun_path="/run/fake-provider.sock"', 'sun_path="/tmp/dbus-test-other"',
                        'sun_path="/tmp/pb run/productbrain/unknown.sock"',
                        'sun_path="/tmp/dbus-test"...', 'sun_path=""'):
            self.check(prefix+'19 connect(3, {sa_family=AF_UNIX, '+address+'}, 99) = 0'+suffix,
                       destinations=scope)
        self.check(prefix+'19 connect(3, {sa_family=AF_UNIX}, 2) = 0'+suffix,destinations=scope)
        self.check(prefix+'19 sendmsg(3, {msg_name={sa_family=AF_UNIX, sun_path="/tmp/proxy.sock"}, msg_namelen=20}, 0) = 1'+suffix,
                   destinations=scope)

    def test_bus_address_cannot_be_remote_or_ambiguous(self):
        self.assertEqual(_private_bus('unix:abstract=/tmp/dbus-local,guid='+'a'*32),'@/tmp/dbus-local')
        for address in ('tcp:host=localhost,port=123', 'unix:path=/tmp/one;unix:path=/tmp/two',
                        'unix:path=/tmp/one,other=ignored','unix:path=/tmp/one%20two'):
            with self.assertRaises(ValueError):
                _private_bus(address)

    def test_encoded_space_accessibility_is_bound_to_exact_runtime(self):
        runtime = Path("/tmp/PB ordinary GUI/run")
        address = "unix:path=/tmp/PB%20ordinary%20GUI/run/at-spi/bus_0,guid=" + "a"*32
        self.assertEqual(_private_bus(address, accessibility_runtime=runtime),
                         "/tmp/PB ordinary GUI/run/at-spi/bus_0")
        for changed in (address.replace("bus_0", "proxy"), address.replace("run/at-spi", "run/other"),
                        address.replace("%20", "%2f"), address.replace("unix:path", "unix:abstract"),
                        address.replace("PB%20ordinary", "outside%20ordinary"),
                        address.replace("bus_0", "bus_0;unix:path=/tmp/outside"),
                        address.replace("bus_0", "../bus_0")):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                _private_bus(changed, accessibility_runtime=runtime)
        with self.assertRaises(ValueError):
            _private_bus(address)

    def test_failure_diagnostic_is_category_only(self):
        self.trace.write_text('19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n19 connect(3, {sa_family=AF_UNIX, sun_path="/tmp/private-name"}, 99) = 0\n19 +++ exited with 0 +++\n',encoding="ascii")
        scope=(frozenset(("/tmp/dbus-test",)),"/tmp/test-run/productbrain")
        self.assertEqual(failure_category(self.trace,19,destinations=scope),"unapproved_or_opaque_local_destination:connect:unrecognized_absolute")
        self.assertFalse(inspect(self.trace,19,destinations=scope))
        self.trace.write_text('19 socket(AF_INET, SOCK_STREAM, 0) = 3\n19 +++ exited with 0 +++\n',encoding="ascii")
        self.assertEqual(failure_category(self.trace,19),"direct_ip_family:socket")

    def test_local_diagnostics_never_emit_address_or_payload(self):
        scope=(frozenset(("/tmp/dbus-test",)),"/tmp/test-run/productbrain")
        prefix='19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
        suffix='\n19 +++ exited with 0 +++\n'
        for address, category in (
                ('{sa_family=AF_UNIX}', 'missing_path'),
                ('{sa_family=AF_UNIX, sun_path=""}', 'empty_path'),
                ('{sa_family=AF_UNIX, sun_path=0x123}', 'opaque_path'),
                ('{sa_family=AF_UNIX, sun_path="/tmp/private"...}', 'truncated_path'),
                (r'{sa_family=AF_UNIX, sun_path="/tmp/private\001"}', 'escaped_path'),
                ('{sa_family=AF_UNIX, sun_path=@"/tmp/private"}', 'unrecognized_abstract'),
                ('{sa_family=AF_UNIX, sun_path="/tmp/test-run/productbrain/private"}', 'unrecognized_owner_endpoint'),
                ('{sa_family=AF_UNIX, sun_path="/run/dbus/system_bus_socket"}', 'system_bus'),
                ('{sa_family=AF_UNIX, sun_path="relative-private"}', 'unrecognized_relative'),
                ('{sa_family=AF_UNIX, sun_path="/tmp/private", unexpected=1}', 'unrecognized_address_shape')):
            with self.subTest(category=category):
                self.trace.write_text(prefix+'19 connect(3, '+address+', 99) = 0'+suffix,encoding="ascii")
                self.assertEqual(failure_category(self.trace,19,destinations=scope),
                                 "unapproved_or_opaque_local_destination:connect:"+category)
                self.assertFalse(inspect(self.trace,19,destinations=scope))
        for operation,args in (
                ("sendto",'3, "secret-payload", 14, 0, {sa_family=AF_UNIX, sun_path="/tmp/private"}, 99'),
                ("sendmsg",'3, {msg_name={sa_family=AF_UNIX, sun_path="/tmp/private"}, msg_namelen=99}, 0'),
                ("sendmmsg",'3, [{msg_hdr={msg_name={sa_family=AF_UNIX, sun_path="/tmp/private"}, msg_namelen=99}}], 1, 0')):
            self.trace.write_text(prefix+'19 '+operation+'('+args+') = 0'+suffix,encoding="ascii")
            self.assertEqual(failure_category(self.trace,19,destinations=scope),
                             "unapproved_or_opaque_local_destination:"+operation+":unrecognized_absolute")
            self.assertFalse(inspect(self.trace,19,destinations=scope))

    def test_detailed_rejection_categories_are_bounded_and_do_not_permit(self):
        scope=(frozenset(("/tmp/dbus-test",)), "/tmp/pb run/productbrain")
        addresses = (
            ("/var/run/nscd/socket", "-1 ENOENT (No such file)", "nscd:missing"),
            ("/run/user/1234/pulse/native", "-1 ECONNREFUSED (Connection refused)", "pulse:refused"),
            ("/tmp/pb run/dconf/user", "0", "dconf:completed"),
            ("/tmp/pb run/at-spi/bus_9", "-1 EINPROGRESS (Operation now in progress)", "other_accessibility:in_progress"),
            ("/tmp/pb run/name-secret", "-1 EACCES (Permission denied)", "other_disposable_runtime:permission_denied"),
            ("/tmp/.X11-unix/X88", "0", "other_x11:completed"),
            ("/run/very-secret", "-1 ENOTSOCK (Socket operation on non-socket)", "other_system_runtime:not_socket"),
            ("/private-identifier", "0", "unrecognized_absolute:completed"),
        )
        self.trace.write_text('19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'+
            "".join(f'19 connect(3, {{sa_family=AF_UNIX, sun_path="{path}"}}, 99) = {ret}\n' for path,ret,_ in addresses)+
            '19 +++ exited with 0 +++\n', encoding="ascii")
        report=failure_category(self.trace,19,destinations=scope,details=True)
        for path,_,category in addresses:
            self.assertIn("connect:"+category,report)
            self.assertNotIn(path, report)
        self.assertFalse(inspect(self.trace,19,destinations=scope))
        self.assertEqual(failure_category(self.trace,19,destinations=scope),
                         "unapproved_or_opaque_local_destination:connect:unrecognized_absolute")
        # A failed connection attempt is still a rejection, not evidence of no attempt.
        self.trace.write_text('19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
            '19 connect(3, {sa_family=AF_UNIX, sun_path="/var/run/nscd/socket"}, 99) = -1 ENOENT (No such file)\n'
            '19 +++ exited with 0 +++\n', encoding="ascii")
        self.assertFalse(inspect(self.trace,19,destinations=scope))

    def test_orthogonal_family_diagnostic_never_overrides_broker_denial(self):
        scope=(frozenset(("/tmp/dbus-test",)), "/tmp/pb run/productbrain")
        prefix=('19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
                '19 connect(3, {sa_family=AF_UNIX, sun_path="/run/dbus/system_bus_socket"}, 99) = 0\n')
        suffix='19 +++ exited with 0 +++\n'
        for later, expectation in (
            ("", "not_observed"),
            ("19 socket(AF_INET6, SOCK_STREAM, 0) = -1 EPERM (Operation not permitted)\n", "attempt_observed"),
            ("19 connect(3, 0xff, 16) = -1 EFAULT (Bad address)\n", "indeterminate"),
            ("19 io_uring_setup(12, 0xff) = -1 EPERM (Operation not permitted)\n", "indeterminate"),
        ):
            self.trace.write_text(prefix+later+suffix,encoding="ascii")
            report=failure_category(self.trace,19,destinations=scope,details=True)
            self.assertIn("system_bus:completed",report)
            self.assertIn("direct_ip_family="+expectation,report)
            self.assertNotIn("/run/dbus",report)
            self.assertFalse(inspect(self.trace,19,destinations=scope))
        self.trace.write_text(prefix,encoding="ascii")
        self.assertEqual(failure_category(self.trace,19,destinations=scope,details=True),
                         "incomplete_or_unrecognized_process_records")

    def test_streaming_crosses_previous_whole_file_limit_and_checks_tail(self):
        prefix = b'19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
        record = b'19 sendto(3, "' + b'x'*256 + b'", 256, 0, NULL, 0) = 256\n'
        tail = b'19 +++ exited with 0 +++\n'
        with self.trace.open("wb") as stream:
            stream.write(prefix)
            for _ in range((9*1024*1024)//len(record)+1):
                stream.write(record)
            stream.write(tail)
        self.assertGreater(self.trace.stat().st_size, 8*1024*1024)
        self.assertTrue(inspect(self.trace,19))
        with self.trace.open("r+b") as stream:
            stream.seek(-len(tail),2)
            stream.write(b'19 socket(AF_INET6, SOCK_STREAM, 0) = 5\n'+tail)
        self.assertEqual(failure_category(self.trace,19),"direct_ip_family:socket")
        with self.trace.open("r+b") as stream:
            stream.seek(-1,2)
            stream.truncate()
        self.assertFalse(inspect(self.trace,19))

    def test_stream_limits_fail_closed(self):
        with patch("scripts.sample_network_witness._MAX_TRACE_BYTES",100):
            self.check('19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
                       '19 sendto(3, "'+'x'*100+'", 100, 0, NULL, 0) = 100\n'
                       '19 +++ exited with 0 +++\n')
        with patch("scripts.sample_network_witness._MAX_RECORD_BYTES",40):
            self.check('19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
                       '19 sendto(3, "'+'x'*100+'", 100, 0, NULL, 0) = 100\n'
                       '19 +++ exited with 0 +++\n')
        with patch("scripts.sample_network_witness._MAX_PROCESSES",1):
            self.check('19 socket(AF_UNIX, SOCK_STREAM, 0) = 3\n'
                       '20 socket(AF_UNIX, SOCK_STREAM, 0) = 4\n'
                       '20 +++ exited with 0 +++\n19 +++ exited with 0 +++\n')
