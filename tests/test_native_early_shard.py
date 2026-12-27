import ast
from pathlib import Path
import re
import unittest
ROOT=Path(__file__).resolve().parents[1]
DRIVER=(ROOT/'scripts/smoke_linux_ordinary_gui.py').read_text()
SHELL=(ROOT/'scripts/verify_desktop_linux.sh').read_text()

class EarlyShardTests(unittest.TestCase):
    def test_new_parent_is_setup_only_and_normal(self):
        node=next(n for n in ast.parse(DRIVER).body if isinstance(n,ast.FunctionDef) and n.name=='prepare_early_shard_parent')
        source=ast.get_source_segment(DRIVER,node)
        for text in ('with launched(binary,cwd)','Save draft','Quit','incumbent_snapshot(cwd)','autostart_sentinel(cwd)'):
            self.assertIn(text,source)
        self.assertNotIn('PRODUCTBRAIN_',source);self.assertNotIn('qualify(',source.split('"""')[-1]);self.assertNotIn('copy',source.split('"""')[-1])
    def test_exact_only_one_partition_and_unchanged_default(self):
        main=DRIVER[DRIVER.index('def main():'):]
        block=main.split('if not args.early_independent_sharded:',1)[1].split('if args.early_independent_only:return independent.status()',1)[0]
        self.assertEqual(re.findall(r'run_independent\("([a-z-]+)"',block),['stable-case-edit','exact-reader-error-return','managed-workspace-profiles','historical-import','local-lifecycle'])
        self.assertIn('early_shard=0',SHELL);self.assertIn('PB_ORDINARY_EARLY_SHARD_REVIEWED:-0',SHELL)
        self.assertIn('start_gui_lane early 499',SHELL);self.assertIn('shard_parent="$RUNNER_TEMP/pbsh"',SHELL)
        self.assertIn('cat "$root/gui-early.log" >> "$root/gui-ordinary.log"',SHELL)
        self.assertIn('"${gui_results[early]:-1}" == 0',SHELL)
        self.assertIn('== 7 ]]',SHELL)
