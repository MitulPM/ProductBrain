"""Synthetic parser/guard tests. Never launches bwrap or strace locally."""
import os
import re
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
            'sendto(3, "x", 1, 0, NULL, 0) = 1\nrecvfrom(4, "x", 1, 0, NULL, NULL) = 1\n'
            'exit_group(0) = ?\n+++ exited with 0 +++\n')

    def test_trace_capture_preserves_two_fds_and_rejects_abbreviation(self):
        with TemporaryDirectory() as folder,mock.patch.object(cap,"stock",return_value=True), \
                mock.patch.object(cap,"run",return_value=("ok",b"")) as execute:
            root=Path(folder);self.traces(root)
            self.assertEqual(cap.trace_probe(root)["state"],"observed")
            args=execute.call_args.args[0]
            self.assertEqual(args[args.index("-s")+1],"2")
            file=root/"call.12";complete=file.read_text()
            file.write_text(complete.replace("[3, 4]","[...]"))
            evidence,report=cap.trace_diagnostics(root)
            self.assertIsNone(evidence)
            self.assertEqual(report["reason"],"socketpair-array-abbreviated")
            for old,new in (('"x"','""...'),('"x"','"y"'),("SOCK_STREAM","SOCK_DGRAM"),
                            ("SOCK_CLOEXEC","SOCK_NONBLOCK"),("0, [3, 4]","1, [3, 4]")):
                file.write_text(complete.replace(old,new))
                self.assertIsNone(cap.trace_summary(root))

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

    def test_self_restriction_probe_requires_exact_fixed_completion(self):
        for status,report,expected in (("ok",b"abi=6\ncomplete\n","synthetic-controls-observed"),
                                      ("refused",b"abi=6\n","held"),
                                      ("ok",b"abi=6\ncomplete\nprivate-canary","held"),
                                      ("ok",b"complete\n","held")):
            with TemporaryDirectory() as folder,mock.patch.object(cap,"stock",return_value=True):
                root=Path(folder)
                def execute(args,cwd,**kwargs):
                    if args[0]==cap.TOOLS["cc"]:
                        (root/"control").write_bytes(b"synthetic")
                        return "ok",b""
                    return status,report
                with mock.patch.object(cap,"run",side_effect=execute):
                    data=cap.self_restriction_probe(root)
                self.assertEqual(data["state"],expected)
                self.assertFalse(data["qualifies_recipient"])
                self.assertNotIn("private-canary",str(data))

    def test_protected_broker_probe_holds_without_complete_exit_or_cleanup(self):
        for status,report,survivor,expected in (
            ("ok",b"synthetic-protected-broker-complete\n",False,"synthetic-broker-observed"),
            ("refused",b"synthetic-protected-broker-complete\n",False,"held"),
            ("ok",b"synthetic-protected-broker-complete\nprivate-canary",False,"held"),
            ("ok",b"synthetic-protected-broker-complete\n",True,"held")):
            with TemporaryDirectory() as folder,mock.patch.object(cap,"stock",return_value=True):
                root=Path(folder)
                def execute(args,cwd,**kwargs):
                    if args[0]==cap.TOOLS["cc"]:
                        (root/"control").write_bytes(b"synthetic")
                        return "ok",b""
                    if survivor:(cwd/"synthetic-survivor").touch()
                    return status,report
                with mock.patch.object(cap,"run",side_effect=execute):
                    data=cap.protected_broker_probe(root,{"state":"synthetic-controls-observed"})
                self.assertEqual(data["state"],expected)
                self.assertFalse(data["qualifies_recipient"])
                self.assertFalse(data["durable_grant_revocation"])
                self.assertNotIn("private-canary",str(data))

    def test_product_acceptance_never_emitted(self):
        with TemporaryDirectory() as folder,mock.patch.dict(os.environ,{**ENV,"RUNNER_TEMP":folder},clear=True), \
                mock.patch.object(cap.os,"geteuid",return_value=Path(folder).stat().st_uid), \
                mock.patch.object(cap,"namespace_probe",return_value={"state":"observed"}), \
                mock.patch.object(cap,"trace_probe",return_value={"state":"observed"}), \
                mock.patch.object(cap,"self_restriction_probe",return_value={"state":"synthetic-controls-observed"}), \
                mock.patch.object(cap,"protected_broker_probe",return_value={"state":"synthetic-broker-observed"}), \
                mock.patch("scripts.host_capability_grant_calibration.calibrate",return_value={"state":"synthetic-grant-calibration-observed","qualifies_recipient":False}), \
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
        # Isolate the designated job regardless of which independent
        # comparison/diagnostic job follows it in the workflow.
        following=re.search(r"\n  [A-Za-z0-9_-]+:[ \t]*(?:\n|$)",workflow[start:])
        end=start+following.start() if following else len(workflow)
        step=workflow[start:end]
        self.assertIn("bash scripts/verify_desktop_linux.sh",workflow[:start])
        for item in ("github.event_name == 'pull_request'","github.base_ref == 'develop'",
                     "github.head_ref == 'feat/ordinary-product-understanding'",
                     "github.event.pull_request.head.repo.full_name == github.repository",
                     "github.event.pull_request.draft == true","persist-credentials: false",
                     "timeout-minutes: 1","PB_HOST_CAPABILITY_TRIAL: '1'",
                     "python3 scripts/smoke_linux_host_capability.py"):
            self.assertIn(item,step)
        for item in ("success()","needs:","continue-on-error","github.event_name == 'push'","GITHUB_OUTPUT","--allow-unauthenticated","trusted=yes"):
            self.assertNotIn(item,step)
        for item in ("timeout-minutes: 8","timeout-minutes: 3",
                     "Dir::Etc::sourceparts=-","Dir::State::lists=",
                     "https://archive.ubuntu.com/ubuntu noble main universe",
                     "https://security.ubuntu.com/ubuntu noble-security main universe",
                     "signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg",
                     "Acquire::AllowInsecureRepositories=false","APT::Get::AllowUnauthenticated=false",
                     "APT::Update::Error-Mode=any","--no-install-recommends --no-remove --no-upgrade",
                     'install -y --no-install-recommends --no-remove --no-upgrade "bubblewrap=$candidate"',
                     "dpkg-query -W","/usr/bin/bwrap --version",
                     "always() && !cancelled() && steps.capability_checkout.outcome == 'success'"):
            self.assertIn(item,step)
        acquire=step[step.index("Acquire only signed stock"):step.index("Observe disposable host")]
        self.assertEqual(acquire.count("sudo apt-get"),2)
        self.assertNotIn("install -y strace",acquire)
        # The job budget is intentionally 8m only for its optional
        # parallel public-package and offline inherited-channel control.
        header=step[:step.index("    steps:")]
        self.assertEqual(re.findall(r"^    timeout-minutes: ([0-9]+)$",header,re.M),["8"])
        self.assertIn("permissions:\n      contents: read",header)
        native=workflow[:start]
        self.assertNotIn("needs: prb012-host-capability",native)
        self.assertNotIn("PB_CODEX_FD_CHARACTERIZATION",native)
        self.assertNotIn("smoke_codex_combined_capabilities.py",native)
        combined=step[step.index("Observe pinned no-model Codex inherited channel"):]
        for item in ("timeout-minutes: 3","timeout --kill-after=2s 8s",
                     "timeout --kill-after=3s 72s","timeout --kill-after=4s 60s",
                     "npm_config_registry=https://registry.npmjs.org/",
                     'npm_config_userconfig="$work/user.npmrc"','npm_config_globalconfig="$work/global.npmrc"',
                     'chmod 600 "$work/user.npmrc" "$work/global.npmrc"',
                     '@openai/codex@0.172.0','--ignore-scripts --no-audit --no-fund --save-exact',
                     'sha512-[A-Za-z0-9+/=]+','sudo unshare --net -- sudo -u "$USER" env -i',
                     "PB_CODEX_STARTUP_CHARACTERIZATION=1 PB_CODEX_FD_CHARACTERIZATION=1",
                     "smoke_codex_combined_capabilities.py",
                     "public package acquisition timeout","public package launcher unavailable",
                     "bounded public package acquisition refused"):
            self.assertIn(item,combined)
        for item in ("npm_config_userconfig=/dev/null","npm_config_globalconfig=/dev/null",
                     "PB_CODEX_STARTUP_OBSERVED=1","GITHUB_TOKEN","OPENAI_API_KEY","NPM_TOKEN",
                     "turn/start","--allow-unauthenticated"):
            self.assertNotIn(item,combined)
        wrapper=(root/"scripts/verify_desktop_linux.sh").read_text()
        self.assertNotIn("host_capability",wrapper)
        self.assertNotIn("Native CI capability",wrapper)

    def test_trace_diagnostics_counts_and_alignment(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);self.traces(root)
            file=root/"call.12"
            file.write_text(file.read_text().replace(" = ","     = "))
            evidence,report=cap.trace_diagnostics(root)
            self.assertEqual(evidence,{"child_followed":True,"local_socket_observed":True})
            self.assertEqual(report,{"reason":"complete","unexpected_class":"none","counts":{
                "files":2,"normal_exits":2,"successful_spawns":1,"successful_execs":2,
                "socket_pairs":1,"sends":1,"receives":1}})
            self.traces(root)
            original=file.read_text()
            file.write_text(original.replace("recvfrom(4,","recvfrom(9,"))
            evidence,report=cap.trace_diagnostics(root)
            self.assertFalse(evidence["local_socket_observed"])
            self.assertEqual(report["reason"],"socket-correspondence")
            self.assertEqual(report["counts"]["receives"],1)
            file.write_text(original.replace("sendto(3,","getsockopt(3,").replace('"x"', '"synthetic-private-canary"'))
            evidence,report=cap.trace_diagnostics(root)
            self.assertIsNone(evidence)
            self.assertEqual(report["reason"],"unexpected-child-call")
            self.assertEqual(report["unexpected_class"],"socket-metadata")
            self.assertEqual((report["metadata_call"],report["metadata_pair_end"],report["metadata_status"]),
                             ("getsockopt","first","unparsed"))
            self.assertNotIn("synthetic-private-canary",str(report))
            self.assertNotIn(str(root),str(report))
            file.write_text(original.replace("+++ exited with 0 +++","+++ killed by SIGKILL +++"))
            self.assertEqual(cap.trace_diagnostics(root)[1]["reason"],"normal-exit-missing")
            self.traces(root)
            file.rename(root/"call.13")
            self.assertEqual(cap.trace_diagnostics(root)[1]["reason"],"spawn-identity")
            (root/"call.13").unlink()
            self.assertEqual(cap.trace_diagnostics(root)[1]["reason"],"trace-file-count")
