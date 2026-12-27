"""Synthetic narrow optional diagnostic gate; no native proof claim."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import hashlib
import json
from scripts.b1_guest_suspend import optional_artifact_admission as gate


class AdmissionTest(TestCase):
    def test_only_known_isolated_failure_with_exact_retained_artifacts_admits(self):
        registry=Path(__file__).resolve().parents[1]/"scripts/smoke_linux_marker_registry.json"
        markers=json.loads(registry.read_text())["literal_markers"]
        lines=[x for x in markers if x!=gate.MISSING]+[gate.DUPLICATE]
        failure='Native independent phase failed: serializer-recovery: atspi_error: Method "Get" with signature "ss" on interface "org.freedesktop.DBus.Properties" could not be processed as object /org/a11y/atspi/accessible/110 does not exist'
        terminal='Native independent phase failures: serializer-recovery'
        with TemporaryDirectory() as name:
            root=Path(name);package=root/"build.deb";candidate=root/"candidate.deb";engine=root/"engine"
            package.write_bytes(b"synthetic exact package");candidate.write_bytes(package.read_bytes());engine.write_bytes(b"synthetic engine")
            package_hash=hashlib.sha256(package.read_bytes()).hexdigest();engine_hash=hashlib.sha256(engine.read_bytes()).hexdigest()
            ordinary=root/"gui-ordinary.log"
            for log in gate.LOGS:
                if log=="gui-ordinary.log":continue
                required=gate.REQUIRED_LOG_MARKERS.get(log,set())
                for marker in required:lines.remove(marker)
                (root/log).write_text("\n".join(sorted(required))+"\n" if required else "synthetic bounded log\n")
            def write(rows):ordinary.write_text("\n".join(rows)+"\n")
            def check():return gate.admitted(root,registry,package_hash,engine,engine_hash,package)
            exact=lines+[failure,terminal];write(exact);self.assertTrue(check())
            for bad in (lines+[failure],lines+[terminal],exact+[failure],exact+[gate.MISSING],exact[1:],exact+["FAIL: other"]):
                write(bad);self.assertFalse(check())
            write(exact);rollback=root/"installer-rehearsal.log";original=rollback.read_text()
            rollback.write_text("wrong log\n");write(exact+original.splitlines());self.assertFalse(check())
            rollback.write_text(original);write(exact);candidate.write_bytes(b"other");self.assertFalse(check())
            candidate.write_bytes(package.read_bytes());engine.write_bytes(b"other");self.assertFalse(check())
            engine.write_bytes(b"synthetic engine");package.write_bytes(b"other");self.assertFalse(check())
