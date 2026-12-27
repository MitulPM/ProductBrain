import json
from pathlib import Path
import unittest
from scripts.smoke_codex_startup_characterization import summarize


class CharacterizationTest(unittest.TestCase):
    def test_fixed_only(self):
        root = Path("/private/synthetic")
        binary = Path("/runtime/codex")
        trace = b'[pid 14] openat(AT_FDCWD, "/private/synthetic/profile", O_RDONLY) = 3\nconnect(0x3, 0x0, 0x0) = -1\nopenat(3, "/unrelated/PRIVATE-SECRET", O_RDONLY) = -1\nUNKNOWN SECRET\n'
        result = summarize(trace, root, binary)
        self.assertEqual(result["call_categories"]["file"], 2)
        self.assertEqual(result["call_categories"]["network"], 1)
        self.assertEqual(result["call_categories"]["unparsed"], 1)
        self.assertEqual(result["first_path_classes"]["disposable"], 1)
        self.assertEqual(result["first_path_classes"]["other_absolute"], 1)
        self.assertNotIn("SECRET", json.dumps(result))
        self.assertNotIn("private", json.dumps(result))

    def test_stream_split_no_raw_retention(self):
        from scripts.smoke_codex_startup_characterization import Trace
        trace = Trace(Path("/private/synthetic"), Path("/runtime/codex"))
        raw = b'[pid 14] openat(AT_FDCWD, "/private/synthetic/SECRET", O_RDONLY) = 3\nconnect(0,0,0) = -1\n'
        # Cross arbitrary chunk boundaries. Only incomplete line retained.
        for offset in range(0,len(raw),7):
            trace.frames.feed(raw[offset:offset+7])
        trace.frames.finish()
        self.assertEqual(trace.frames.pending,b"")
        self.assertEqual(trace.result()["call_categories"]["file"],1)
        self.assertEqual(trace.result()["call_categories"]["network"],1)
        self.assertNotIn("SECRET",json.dumps(trace.result()))

    def test_stream_limits_and_truncated(self):
        from scripts.smoke_codex_startup_characterization import Frames,StreamHeld
        for label in ("stdout","trace"):
            def stream():
                return Frames(label,4,2,20,lambda _:None)
            for raw,reason in ((b"abcde", "line-limit"),(b"a\na\na\n","record-limit"),(b"x"*21,"byte-limit")):
                with self.assertRaises(StreamHeld) as err:
                    stream().feed(raw)
                self.assertEqual(err.exception.state,label+"-"+reason)
            frame=stream();frame.feed(b"partial"[:4])
            with self.assertRaises(StreamHeld) as err:
                frame.finish()
            self.assertEqual(err.exception.state,label+"-truncated")

    def test_initialization_once_and_clean_exit(self):
        from scripts.smoke_codex_startup_characterization import Trace,Initialization,terminal_result,StreamHeld
        trace=Trace(Path("/private/synthetic"),Path("/runtime/codex"))
        trace.frames.feed(b"connect(0,0,0) = -1\n")
        ready=[];init=Initialization(lambda:ready.append(True))
        response=b'{"id":1,"result":{"userAgent":"codex/0.172.0-alpha.2","private":"SECRET"}}\n'
        init.frames.feed(response[:32]);self.assertEqual(ready,[])
        init.frames.feed(response[32:]);self.assertEqual(ready,[True])
        self.assertEqual(terminal_result(trace,init,0,True)["state"],"startup-observed")
        self.assertEqual(terminal_result(trace,init,1,True)["state"],"process-exit-held")
        self.assertEqual(terminal_result(trace,init,0,False)["state"],"stream-timeout")
        with self.assertRaises(StreamHeld):
            init.frames.feed(response)
        self.assertEqual(ready,[True])
        for invalid in (b'{"id":true,"result":{"userAgent":"codex/0.172.0"}}\n',
                        b'{"id":1,"method":"request","result":{"userAgent":"codex/0.172.0"}}\n',
                        b'{"id":1,"result":{"userAgent":"other"}}\n'):
            with self.assertRaises(StreamHeld):
                Initialization(lambda:self.fail("must not send initialized")).frames.feed(invalid)

    def test_real_size_regression_over_old_raw_cap(self):
        from scripts.smoke_codex_startup_characterization import Trace
        trace=Trace(Path("/private/synthetic"),Path("/runtime/codex"))
        line=b'openat(AT_FDCWD, "/private/synthetic/SECRET", O_RDONLY) = 3\n'
        repeats=6000
        self.assertGreater(len(line)*repeats,256*1024)
        for _ in range(repeats):
            trace.frames.feed(line)
        trace.frames.finish()
        self.assertEqual(trace.frames.pending,b"")
        self.assertEqual(trace.result()["call_categories"]["file"],repeats)
        self.assertNotIn("SECRET",json.dumps(trace.result()))
