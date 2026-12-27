"""Pure contract tests; never invoke systemd, network probes, or an agent."""
import hashlib
import json
from unittest import TestCase,mock
from scripts.b1_guest_suspend.protected_recipient_service import *


class ServiceContract(TestCase):
    def record(self):
        return {"candidate":"1"*40,"tree":"2"*40,"binary_sha256":"3"*64,"binary_size":100,
                "helper_sha256":"4"*64,"helper_size":20,"config_sha256":hashlib.sha256(config_bytes()).hexdigest(),
                "controller_pid":42,"session_id":"5"*32,"binding_sha256":"6"*64,"wire_sha256":"7"*64,"wire_size":20}

    def test_hard_disabled_no_service_or_guest_probe(self):
        with mock.patch("scripts.b1_guest_suspend.protected_recipient_service.subprocess.run",side_effect=AssertionError("external action")):
            with self.assertRaises(Held):qualified_launch_argv()
            argv=fixed_launch_argv()
        self.assertEqual(argv[:4],["/usr/bin/systemd-run","--pipe","--wait","--unit=pb-protected-recipient.service"])
        self.assertIn("--property=User=65533",argv)
        self.assertIn("--property=Group=65533",argv)
        self.assertIn("--property=RootDirectory=/opt/pb-protected-recipient/root",argv)
        self.assertIn("--property=PrivateNetwork=yes",argv)
        self.assertIn("--property=RestrictAddressFamilies=AF_UNIX",argv)
        binds=[arg for arg in argv if arg.startswith("--property=BindReadOnlyPaths=")]
        self.assertEqual(len(binds),1)
        self.assertIn("/run/pb-protected-recipient/broker.sock:/run/productbrain-context/broker.sock",binds[0])
        self.assertEqual(argv[-4:],["--","/usr/bin/python3","-I","/opt/productbrain/preflight.py"])
        self.assertNotIn("--collect",argv)

    def test_exact_config_standard_stdio_no_token_or_fd(self):
        text=config_bytes()
        self.assertIn(b'[mcp_servers.productbrain]\ncommand = "/usr/bin/python3"',text)
        self.assertIn(b'args = ["-I", "/opt/productbrain/mcp_helper.py"]',text)
        for word in (b'token',b'http',b'fd=',b'/home/',b'credentials'):
            self.assertNotIn(word,text)

    def test_admission_shape_and_strict_identity(self):
        row=self.record()
        self.assertEqual(admission(json.dumps(row).encode()),row)
        for key,value in (("controller_pid",True),("binary_size",0),("binary_sha256","bad"),("candidate","other"),("session_id","bad")):
            with self.subTest(key=key),self.assertRaises(Held):admission(json.dumps({**row,key:value}).encode())
        with self.assertRaises(Held):admission(json.dumps({**row,"path":"/arbitrary"}).encode())
        with self.assertRaises(Held):admission(b'{"candidate":"a","candidate":"b"}')

    def test_negative_guards_refuse_successful_open_and_socket(self):
        with mock.patch("scripts.b1_guest_suspend.protected_recipient_service.os.open",return_value=10),mock.patch("scripts.b1_guest_suspend.protected_recipient_service.os.close") as close:
            with self.assertRaises(Held):negative_file("/synthetic/canary")
            close.assert_called_once_with(10)
        with mock.patch("scripts.b1_guest_suspend.protected_recipient_service.os.open",side_effect=PermissionError):negative_file("/synthetic/canary")
        with mock.patch("scripts.b1_guest_suspend.protected_recipient_service.socket.socket") as sock:
            with self.assertRaises(Held):negative_ip(socket.AF_INET)
            sock.return_value.close.assert_called_once()

    def test_child_preflight_refuses_wrong_uid_before_access(self):
        with mock.patch("scripts.b1_guest_suspend.protected_recipient_service.os.getuid",return_value=0),mock.patch("scripts.b1_guest_suspend.protected_recipient_service.Path.lstat",side_effect=AssertionError("file read")):
            with self.assertRaises(Held):child_preflight()

    def test_binding_reader_exact_admission_claim_not_tool_input(self):
        from engine.python import protected_mcp_wire as wire
        from hashlib import sha256
        from scripts.b1_guest_suspend import protected_recipient_service as svc
        raw=wire.binding_bytes(wire.Binding("a"*32,"5"*32))
        row={**self.record(),"binding_sha256":sha256(raw).hexdigest()}
        admission_raw=json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
        def reader(path,limit):
            if path==svc.ADMISSION:return admission_raw
            if path==svc.BINDING:return raw
            raise AssertionError("unexpected path")
        with mock.patch.multiple(svc.os,getuid=mock.Mock(return_value=UID),geteuid=mock.Mock(return_value=UID),
                                 getgid=mock.Mock(return_value=UID),getegid=mock.Mock(return_value=UID),getgroups=mock.Mock(return_value=[])),mock.patch.object(svc,"read_immutable_control",side_effect=reader),mock.patch.object(svc,"exact_file") as checked:
            self.assertEqual(svc.read_binding(),wire.Binding("a"*32,"5"*32))
            checked.assert_called_once_with(svc.WIRE,row["wire_sha256"],row["wire_size"],65536,mode=0o444)
            raw=wire.binding_bytes(wire.Binding("b"*32,"5"*32))
            with self.assertRaises(ValueError):svc.read_binding()
            row["binding_sha256"]=sha256(raw).hexdigest();row["session_id"]="f"*32
            admission_raw=json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
            with self.assertRaises(ValueError):svc.read_binding()
