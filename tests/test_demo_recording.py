"""Offline recording artifacts must preserve output and stay safe to open locally."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location(
    "demo_recording", Path(__file__).resolve().parents[1] / "scripts/demo_recording.py")
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class RecordingTests(unittest.TestCase):
    def test_actual_timing_output_only_and_artifact_status(self):
        with tempfile.TemporaryDirectory() as directory:
            times = iter([10, 10.125, 12.5])
            recorder = module.Recorder(directory, "linux", "Linux SSH", clock=lambda: next(times))
            recorder.command("latch grant --target test")
            recorder.write("grant active\n")
            evidence = recorder.finish(True, {"grant_id": "example"})
            records = [json.loads(line) for line in Path(directory, "linux.cast").read_text().splitlines()]
            self.assertEqual(records[0]["version"], 2)
            self.assertEqual(records[1][0:2], [.125, "o"])
            self.assertEqual(records[2], [2.5, "o", "grant active\r\n"])
            self.assertEqual(evidence["duration_seconds"], 2.5)
            self.assertEqual(json.loads(Path(directory, "linux.json").read_text()), evidence)
            self.assertIn("Completed", Path(directory, "linux.html").read_text())
            with self.assertRaises(RuntimeError):
                recorder.write("too late")

    def test_html_data_does_not_close_script_and_playback_is_offline(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = '</script><img src=x onerror="alert(1)">\u2028&'
            recorder = module.Recorder(directory, "sample", payload)
            recorder.write(payload)
            recorder.finish(False)
            page = Path(directory, "sample.html").read_text()
            self.assertNotIn(payload, page)
            self.assertIn("\\u003c/script\\u003e", page)
            self.assertIn("document.createTextNode", page)
            self.assertNotIn("innerHTML", page)
            self.assertNotIn("fetch(", page)
            self.assertNotIn('<script src=', page)
            self.assertIn("Incomplete / failed", page)
            self.assertIn('id="seek"', page)
            self.assertIn('id="speed"', page)
            module.write_index(directory, [{"slug": "sample", "title": payload, "success": False}])
            index = Path(directory, "index.html").read_text()
            self.assertIn('href="sample.html"', index)
            self.assertNotIn("<img src=x", index)

    def test_streamed_command_output_and_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = module.Recorder(directory, "command", "Command capture")
            result = recorder.run([sys.executable, "-c", "print('real stdout')"], display="python example.py")
            self.assertEqual(result.stdout.strip(), "real stdout")
            self.assertTrue(any("real stdout" in event[2] for event in recorder.events))
            self.assertFalse(any("-c" in event[2] for event in recorder.events))
            with self.assertRaises(subprocess.CalledProcessError):
                recorder.run([sys.executable, "-c", "raise SystemExit(7)"], display="failing command")
            recorder.finish(False)

    def test_reject_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                module.Recorder(directory, "../escape", "Bad path")
            with self.assertRaises(ValueError):
                module.write_index(directory, [{"slug": "../escape", "title": "Bad path"}])

    def test_terminal_newline_conversion_preserves_split_crlf(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = module.Recorder(directory, "newlines", "Terminal lines")
            for chunk in ["one\n", "two\r\n", "three\r", "\nfour\n"]:
                recorder.write(chunk)
            output = "".join(event[2] for event in recorder.events)
            self.assertEqual(output, "one\r\ntwo\r\nthree\r\nfour\r\n")

    @unittest.skipUnless(shutil.which("node"), "Node is optional for player runtime checks")
    def test_player_renders_ansi_chunks_and_replays_on_seek(self):
        # Minimal DOM checks the real embedded player without a browser package.
        bootstrap = r'''
const assert=require('node:assert/strict');
function element(){return {style:{},children:[],value:'0',textContent:'',
 appendChild(n){this.children.push(n);},replaceChildren(n){this.children=[n];},
 parentElement:{scrollTop:0,scrollHeight:10}};}
const nodes={};
for(const id of ['recording','terminal','play','seek','speed','idle','evidence','time','restart'])nodes[id]=element();
nodes.recording.textContent=JSON.stringify({header:{width:120},events:[[.2,'o','first\n'],[1,'o','second']],evidence:{success:true}});
global.document={getElementById:id=>nodes[id],createElement:element,
createDocumentFragment:element,createTextNode:text=>({textContent:text})};
'''
        checks = r'''
reset();feed('\x1b[3');feed('1mred\x1b[0m\nprogress 10%\rprogress 100%\x1b[K');
assert.equal(lines[0].map(c=>c.c).join(''),'red');
assert.equal(lines[0][0].s.fg,'#f08d8d');
assert.equal(lines[1].map(c=>c.c).join(''),'progress 100%');
nodes.seek.value='1';nodes.seek.oninput();
assert.equal(index,2);assert.equal(position,1);
assert.equal(lines.map(l=>l.map(c=>c.c).join('')).join('\n'),'first\nsecond');
nodes.seek.value='.3';nodes.seek.oninput();
assert.equal(index,1);assert.equal(lines[0].map(c=>c.c).join(''),'first');
'''
        result = subprocess.run([shutil.which("node"), "-"],
                                input=bootstrap + module._PLAYER_JS + checks,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
