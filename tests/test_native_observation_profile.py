"""Unit checks for opt-in qualification counters; never installed evidence."""
from contextlib import redirect_stdout
from io import StringIO
import json
from unittest import TestCase, mock

from scripts import smoke_linux_ordinary_gui as driver


class NativeObservationProfileTests(TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(driver, "_PROFILE", {}).start()

    def enable(self):
        mock.patch.object(driver, "_NATIVE_PROFILE", True).start()
        clock = iter(range(1_000, 100_000, 100))
        mock.patch.object(driver.time, "monotonic_ns", side_effect=lambda: next(clock)).start()

    def test_disabled_has_no_timing_records(self):
        with mock.patch.object(driver, "_NATIVE_PROFILE", False):
            self.assertIsNone(driver._profile_start())
            self.assertIsNone(driver._profile_snapshot())
            driver._profile_finish("x11_key", None, 7)
            self.assertEqual(driver._PROFILE, {})
            with redirect_stdout(StringIO()) as output:
                with driver.qualification_timing("mock"):
                    pass
            self.assertNotIn("Native phase profile:", output.getvalue())

    def test_ax_walk_exact_order_and_early_close_count(self):
        self.enable()
        root, left, right = (mock.Mock(getChildCount=mock.Mock(return_value=count)) for count in (2, 0, 0))
        root.getChildAtIndex.side_effect = lambda index: [left, right][index]
        self.assertEqual(list(driver.Desktop.nodes(root)), [root, left, right])
        calls, elapsed, units = driver._PROFILE["ax_walk_inclusive"]
        self.assertEqual((calls, units), (1, 3))
        self.assertGreater(elapsed, 0)
        iterator = driver.Desktop.nodes(root)
        self.assertIs(next(iterator), root)
        iterator.close()
        self.assertEqual(driver._PROFILE["ax_walk_inclusive"][0::2], (2, 4))

    def test_wait_preserves_poll_delay_result_and_failure(self):
        self.enable()
        desktop = driver.Desktop(mock.Mock(), OSError)
        process = mock.Mock()
        process.poll.return_value = None
        with mock.patch.object(driver.time, "monotonic", side_effect=[10, 10.1, 10.2]), \
                mock.patch.object(driver.time, "sleep") as sleep:
            value = desktop.wait(process, mock.Mock(side_effect=[None, mock.sentinel.found]), "none")
        self.assertIs(value, mock.sentinel.found)
        sleep.assert_called_once_with(0.15)
        self.assertEqual(driver._PROFILE["wait_inclusive"][0::2], (1, 2))
        self.assertEqual(driver._PROFILE["wait_predicate_inclusive"][0], 2)
        self.assertEqual(driver._PROFILE["wait_sleep"][0], 1)
        with mock.patch.object(driver.time, "monotonic", side_effect=[20, 20.1]), \
                mock.patch.object(driver.time, "sleep") as sleep:
            with self.assertRaisesRegex(driver.Failed, "unchanged failure"):
                desktop.wait(process, mock.Mock(side_effect=driver.Failed("unchanged failure")), "none")
        sleep.assert_not_called()
        self.assertEqual(driver._PROFILE["wait_inclusive"][0::2], (2, 3))

    def test_profile_is_numeric_scoped_and_emitted_on_failure(self):
        self.enable()
        with mock.patch.object(driver.subprocess, "run", return_value=mock.Mock(stdout=" result ")), \
                mock.patch.object(driver.time, "monotonic", side_effect=[100, 102]), redirect_stdout(StringIO()) as output:
            with self.assertRaises(driver.Failed):
                with driver.qualification_timing("mock"):
                    self.assertEqual(driver.x11("type", "sensitive-test-argument"), "result")
                    raise driver.Failed("sensitive-test-failure")
        raw = output.getvalue()
        self.assertNotIn("sensitive-test", raw)
        self.assertIn("Native phase elapsed: mock 2.000s", raw)
        self.assertNotIn("PRODUCTBRAIN_", raw)
        record = json.loads(next(line.removeprefix("Native phase profile: ") for line in raw.splitlines()
                                 if line.startswith("Native phase profile: ")))
        self.assertEqual(record["duration_ms"], 2000)
        self.assertEqual(record["metrics"]["x11_type"]["calls"], 1)
        self.assertEqual(record["metrics"]["x11_type"]["units"], 0)
        self.assertGreater(record["metrics"]["x11_type"]["elapsed_ns"], 0)
