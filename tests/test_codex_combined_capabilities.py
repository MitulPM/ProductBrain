import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts import smoke_codex_combined_capabilities as combined


class CombinedCapabilityTest(unittest.TestCase):
    def test_startup_observation_requires_exact_counts(self):
        calls=dict.fromkeys((*combined.startup.CALLS,"other","unparsed","resumed","signals_or_exits"),0)
        paths=dict.fromkeys(("pinned_binary","disposable","system_library","proc","device","system_config","other_absolute","unresolved"),0)
        calls.update(file=2,process=1);paths["disposable"]=2
        actual={"state":"startup-observed","call_categories":calls,"first_path_classes":paths}
        self.assertTrue(combined.observed(actual))
        self.assertFalse(combined.observed({"state":"startup-observed"}))
        self.assertFalse(combined.observed({**actual,"call_categories":{**calls,"file":True}}))
        self.assertFalse(combined.observed({**actual,"first_path_classes":{**paths,"disposable":1}}))

    def test_held_startup_never_runs_fd_even_with_flag(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{"PB_CODEX_FD_CHARACTERIZATION":"1","PB_CODEX_STARTUP_OBSERVED":"1"}):
            root=Path(folder)
            with patch.object(combined.startup,"qualified_binary",return_value=(root,root/"binary")), \
                 patch.object(combined.startup,"probe",return_value={"state":"trace-byte-limit"}), \
                 patch.object(combined.inherited,"run") as run,contextlib.redirect_stdout(io.StringIO()) as output:
                combined.main()
                run.assert_not_called()
                self.assertIn("startup_not_observed",output.getvalue())
                self.assertIn('"qualifies_product": false',output.getvalue())
