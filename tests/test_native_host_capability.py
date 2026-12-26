"""Synthetic parser/guard tests. Never launches bwrap or strace locally."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from scripts import smoke_linux_host_capability as cap


ENV={"GITHUB_ACTIONS":"true","RUNNER_OS":"Linux","RUNNER_ARCH":"X64",
     "GITHUB_EVENT_NAME":"pull_request","GITHUB_BASE_REF":"develop",
     "GITHUB_HEAD_REF":cap.BRANCH,"PB_HOST_CAPABILITY_TRIAL":"1"}


class HostCapabilityTests(TestCase):
    def test_designated_preview_guard(self):
        self.assertTrue(cap.is_trial(ENV))
        for key in ENV:
            self.assertFalse(cap.is_trial({**ENV,key:"invalid"}))
        with mock.patch.dict(os.environ,{},clear=True),mock.patch.object(cap,"namespace_probe") as probe:
            with self.assertRaises(SystemExit):
                cap.main()
            probe.assert_not_called()

    def test_missing_tools_never_invoked(self):
        with TemporaryDirectory() as temp,mock.patch.object(cap,"stock",return_value=False),mock.patch.object(cap,"run") as execute:
            for probe in (cap.namespace_probe,cap.trace_probe):
                result=probe(Path(temp))
                self.assertEqual(result["state"],"unavailable")
                self.assertFalse(result["tool_available"])
            execute.assert_not_called()

    def test_namespace_capability_requires_every_expected_control(self):
        with TemporaryDirectory() as temp, mock.patch.object(cap,"stock",return_value=True), \
                mock.patch.object(cap,"dependencies",return_value={Path("/usr/lib/test.so")}), \
                mock.patch.object(Path,"resolve",return_value=Path("/usr/lib/test.so")), \
                mock.patch.object(cap.os,"readlink",side_effect=lambda p:p.split("/")[-1]+":[1]"), \
                mock.patch.object(cap,"run") as execute:
            observed=b"selected=1\nhidden=1\nchannel=1\n"
            observed+=b"".join(n.encode()+b"="+n.encode()+b":[2]\n" for n in cap.NS)
            execute.return_value=("ok",observed)
            self.assertEqual(cap.namespace_probe(Path(temp))["state"],"observed")
            args=execute.call_args.args[0]
            self.assertNotIn("/home",args)
            self.assertNotIn("/run",args)
            self.assertIn("--unshare-net",args)
            self.assertIn("--unshare-user",args)
            execute.return_value=("ok",observed.replace(b"net=net:[2]",b"net=net:[1]"))
            self.assertEqual(cap.namespace_probe(Path(temp))["state"],"inconclusive")
            execute.return_value=("refused",b"private synthetic tool output")
            result=cap.namespace_probe(Path(temp))
            self.assertEqual(result["state"],"refused")
            self.assertNotIn("private synthetic",str(result))

    def traces(self,root):
        base='execve("/usr/bin/python3", [...], ...) = 0\n'
        (root/"call.11").write_text(base+'vfork() = 12\nwait4(12, [], 0, NULL) = 12\nexit_group(0) = ?\n+++ exited with 0 +++\n')
        (root/"call.12").write_text(base+
            'socketpair(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0, [3, 4]) = 0\n'
            'sendto(3, ""..., 1, 0, NULL, 0) = 1\nrecvfrom(4, ""..., 1, 0, NULL, NULL) = 1\n'
            'exit_group(0) = ?\n+++ exited with 0 +++\n')

    def test_process_and_socket_trace_positive_and_refusals(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);self.traces(root)
            self.assertEqual(cap.trace_summary(root),{"child_followed":True,"local_socket_observed":True})
            file=root/"call.12";original=file.read_text()
            file.write_text(original.replace("recvfrom(4,","recvfrom(9,"))
            self.assertFalse(cap.trace_summary(root)["local_socket_observed"])
            for text in (original.replace("+++ exited with 0 +++",""),
                         original.replace("AF_UNIX","AF_INET"),
                         original.replace("sendto(3","connect(3"),
                         original.replace(" = 1"," <unfinished ...>"),
                         original.replace("+++ exited with 0 +++","+++ killed by SIGKILL +++")):
                file.write_text(text);self.assertIsNone(cap.trace_summary(root))
            self.traces(root)
            file.rename(root/"call.13")
            self.assertIsNone(cap.trace_summary(root))

    def test_product_acceptance_never_emitted(self):
        with TemporaryDirectory() as folder,mock.patch.dict(os.environ,{**ENV,"RUNNER_TEMP":folder},clear=True), \
                mock.patch.object(cap.os,"geteuid",return_value=Path(folder).stat().st_uid), \
                mock.patch.object(cap,"namespace_probe",return_value={"state":"observed"}), \
                mock.patch.object(cap,"trace_probe",return_value={"state":"observed"}), \
                mock.patch("builtins.print") as printed:
            if Path(folder).stat().st_uid==0:
                self.skipTest("runtime refuses root")
            cap.main()
            output=printed.call_args.args[0]
            self.assertIn('"qualifies_product":false',output)
            self.assertIn('"delegated_trace_established":false',output)
            self.assertNotIn("PRODUCTBRAIN_",output)

    def test_workflow_capability_is_independent_draft_preview_only_and_not_a_gate(self):
        root=Path(__file__).resolve().parents[1]
        workflow=(root/".github/workflows/desktop-linux.yml").read_text()
        start=workflow.index("  prb012-host-capability:")
        end=workflow.index("  prb011-db-os-wheel-lock:",start)
        step=workflow[start:end]
        self.assertIn("bash scripts/verify_desktop_linux.sh",workflow[:start])
        for item in ("github.event_name == 'pull_request'","github.base_ref == 'develop'",
                     "github.head_ref == 'feat/ordinary-product-understanding'",
                     "github.event.pull_request.head.repo.full_name == github.repository",
                     "github.event.pull_request.draft == true","persist-credentials: false",
                     "timeout-minutes: 1","PB_HOST_CAPABILITY_TRIAL: '1'",
                     "python3 scripts/smoke_linux_host_capability.py"):
            self.assertIn(item,step)
        for item in ("success()","needs:","continue-on-error","apt-get","sudo","github.event_name == 'push'","GITHUB_OUTPUT"):
            self.assertNotIn(item,step)
        wrapper=(root/"scripts/verify_desktop_linux.sh").read_text()
        self.assertNotIn("host_capability",wrapper)
        self.assertNotIn("Native CI capability",wrapper)
