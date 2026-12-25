#!/usr/bin/env python3
"""Offline wk749 spec checks, plus a native WebKit check on macOS."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from selftest_wk749 import make_stubs
from wk749_spec import prepare_plan


EXAMPLE = HERE.parents[1] / "examples/consumer-ci/webkit.spec.json"
NAVIGATE = {"action": "navigate", "html": "<title>offline fixture</title>"}

DOM_FIXTURE = r"""
const vm = require("node:vm");
const fs = require("node:fs");

class Element {
    textContent = " exact text ";
    events = [];
    disabled = false;
    matches(selector) { return selector === ":disabled" && this.disabled; }
    getAttribute(name) { return name === "data-state" ? "ready" : null; }
    click() { this.events.push("click"); }
}
class Control extends Element {
    focus() { this.events.push("focus"); }
    dispatchEvent(event) { this.events.push(event.type); }
}
class TextArea extends Control {
    set value(value) { this.text = value; }
    get value() { return this.text; }
}
class Input extends Control {
    type = "text";
    set value(value) { this.text = value.replace(/[\r\n]/g, ""); }
    get value() { return this.text; }
}
const element = new Element();
const input = new Input();
const textarea = new TextArea();
const disabled = new Element();
disabled.disabled = true;
let now = 0;
const document = {
    title: "offline",
    querySelectorAll(selector) {
        switch (selector) {
            case "#el": return [element];
            case ".many": return [element, input];
            case "#input": return [input];
            case "#textarea": return [textarea];
            case "#disabled": return [disabled];
            case "#later": return now >= 50 ? [element] : [];
            case "[": throw new SyntaxError("invalid CSS selector");
            default: return [];
        }
    },
};
const context = {
    document, element, input, textarea, ticks: 0,
    HTMLInputElement: Input, HTMLTextAreaElement: TextArea,
    Event: class { constructor(type) { this.type = type; } },
    performance: {now: () => now},
    setTimeout(resolve, ms) { now += ms; resolve(); }
};
vm.createContext(context);
const steps = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
    const results = [];
    for (const {script, ...step} of steps) {
        context.step = step;
        results.push(await vm.runInContext(`(async () => {${script}})()`, context));
    }
    console.log(JSON.stringify(results));
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


class SpecTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wkspec.", dir=os.environ.get("INIX_SELFTEST_DIR"))
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).absolute()
        self.spec = self.base / "spec.json"

    def plan(self, *steps):
        self.spec.write_text(json.dumps({"steps": steps}), encoding="utf-8")
        return prepare_plan(self.spec, self.base)

    def run_js(self, *steps):
        proc = subprocess.run(
            ["node", "-e", DOM_FIXTURE], input=json.dumps(self.plan(NAVIGATE, *steps)[1:]),
            text=True, capture_output=True, check=True, timeout=10,
        )
        return json.loads(proc.stdout)

    def test_example_plan(self):
        plan = prepare_plan(EXAMPLE, self.base)
        self.assertEqual(len(plan), 10)
        self.assertEqual(plan[0]["timeoutMs"], 60000)
        self.assertEqual(plan[1]["timeoutMs"], 5000)
        self.assertEqual(plan[-1]["timeoutMs"], 90000)
        self.assertEqual(plan[-1]["path"], str(self.base / "saved.png"))

    def test_file_and_url_navigation(self):
        page = self.base / "with spaces.html"
        page.write_text("<p>local file</p>", encoding="utf-8")
        plan = self.plan(
            {"action": "navigate", "file": page.name, "timeoutMs": 1234},
            {"action": "navigate", "url": "https://example.test/path?q=1"},
        )
        self.assertEqual(plan[0]["file"], str(page))
        self.assertEqual(plan[0]["timeoutMs"], 1234)
        self.assertEqual(plan[1]["url"], "https://example.test/path?q=1")

    @unittest.skipUnless(sys.platform == "darwin", "requires native WebKit")
    def test_fragment_navigation_preserves_document(self):
        class PageHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(
                    b'<title>Fragment test</title><p id="start">Start</p><p id="target">Target</p>'
                )

            def log_message(self, *args):
                pass

        source = HERE.parents[1] / "docs/research/artifacts/inix-render-plan/wkspec.m"
        driver = self.base / "wkspec"
        subprocess.run(
            ["xcrun", "clang", "-fobjc-arc", "-framework", "WebKit", "-framework", "AppKit",
             "-framework", "Foundation", source, "-o", driver],
            check=True, timeout=30,
        )
        with HTTPServer(("127.0.0.1", 0), PageHandler) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                plan = self.plan(
                    {"action": "navigate", "url": f"{origin}/page", "timeoutMs": 15000},
                    {"action": "evaluate", "expression": "(window.specMarker = 42)", "expect": 42},
                    {"action": "navigate", "url": f"{origin}/page#start", "timeoutMs": 5000},
                    {"action": "evaluate", "expression": "location.hash", "expect": "#start"},
                    {"action": "navigate", "url": f"{origin}/dir/../page#target", "timeoutMs": 5000},
                    {"action": "evaluate", "expression": "location.pathname + location.hash",
                     "expect": "/page#target"},
                    {"action": "evaluate", "expression": "window.specMarker", "expect": 42},
                )
                plan_file = self.base / "spec-plan.json"
                plan_file.write_text(json.dumps(plan), encoding="utf-8")
                proc = subprocess.run([driver, plan_file], capture_output=True, text=True, timeout=30)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("wkspec: ok", proc.stdout)

    def test_invalid_json_and_schema(self):
        for source, expected in [
            ("{", "property name"),
            ('{"steps":[],"steps":[]}', "duplicate JSON key"),
            ('{"steps":[{"action":"evaluate","expect":1e999}]}', "non-finite"),
            ('{"steps":[{"action":"evaluate","expect":NaN}]}', "non-finite"),
            ('{"steps":[]}', "non-empty array"),
            ('{"extra":[]}', "containing only steps"),
            ('{"steps":[{"action":"click","selector":"button"}]}', "step 1: the spec must start"),
        ]:
            with self.subTest(source=source):
                self.spec.write_text(source, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, expected):
                    prepare_plan(self.spec, self.base)

    def test_step_validation(self):
        for step, expected in [
            (None, "object with an action"),
            ({"action": "noop"}, "unknown action"),
            ({"action": "navigate", "html": "", "file": "page.html"}, "exactly one"),
            ({"action": "navigate", "url": "file:///a.html"}, "HTTP or HTTPS"),
            ({"action": "navigate", "file": "missing.html"}, "No such file"),
            ({"action": "snapshot", "path": "../escaped.png"}, "PNG filename"),
            ({"action": "snapshot", "path": "a.jpg"}, "PNG filename"),
            ({"action": "click", "selector": " "}, "selector must be a string with content"),
            ({"action": "click", "selector": "button", "surprise": True}, "unexpected fields"),
            ({"action": "click", "selector": "button", "timeoutMs": True}, "timeoutMs"),
            ({"action": "click", "selector": "button", "timeoutMs": 210001}, "timeoutMs"),
            ({"action": "fill", "selector": "input"}, "missing fields"),
            ({"action": "assertCount", "selector": "button", "expect": True}, "safe integer"),
            ({"action": "assertText", "selector": "p", "expect": None}, "expect must be a string"),
            ({"action": "evaluate", "expression": "1", "expect": [1]}, "JSON primitive"),
        ]:
            with self.subTest(step=step):
                with self.assertRaisesRegex(ValueError, f"step 2: .*{expected}"):
                    self.plan(NAVIGATE, step)
        snap = {"action": "snapshot", "path": "image.png"}
        with self.assertRaisesRegex(ValueError, "step 3: duplicate snapshot"):
            self.plan(NAVIGATE, snap, snap)

    def test_dom_actions_and_assertions(self):
        value = 'quotes " and line breaks\n stay data'
        result = self.run_js(
            {"action": "assertText", "selector": "#el", "expect": " exact text "},
            {"action": "assertAttribute", "selector": "#el", "attribute": "data-state", "expect": "ready"},
            {"action": "assertAttribute", "selector": "#el", "attribute": "absent", "expect": None},
            {"action": "assertCount", "selector": ".many", "expect": 2},
            {"action": "assertCount", "selector": ".missing", "expect": 0},
            {"action": "click", "selector": "#el"},
            {"action": "fill", "selector": "#textarea", "value": value},
            {"action": "evaluate", "expression": "textarea.value", "expect": value},
            {"action": "evaluate", "expression": "element.events.concat(textarea.events)"},
            {"action": "evaluate", "expression": "Promise.resolve(null)", "expect": None},
            {"action": "evaluate", "expression": "undefined"},
        )
        self.assertEqual(result, [""] * 7 + [
            json.dumps(value), '["click","focus","input","change"]', "null", "undefined",
        ])

    def test_text_input_strips_newlines(self):
        result = self.run_js(
            {"action": "fill", "selector": "#input", "value": "first\r\nsecond\nthird\rfourth"},
            {"action": "evaluate", "expression": "input.value", "expect": "firstsecondthirdfourth"},
            {"action": "evaluate", "expression": "input.events"},
        )
        self.assertEqual(result, ["", '"firstsecondthirdfourth"', '["focus","input","change"]'])

    def test_dom_and_javascript_failures(self):
        result = self.run_js(
            {"action": "assertText", "selector": "#el", "expect": "exact text"},
            {"action": "assertAttribute", "selector": "#el", "attribute": "data-state", "expect": None},
            {"action": "assertCount", "selector": ".many", "expect": 1},
            {"action": "assertText", "selector": ".missing", "expect": ""},
            {"action": "click", "selector": ".many"},
            {"action": "click", "selector": "#disabled"},
            {"action": "fill", "selector": "#el", "value": ""},
            {"action": "evaluate", "expression": "42", "expect": "42"},
            {"action": "evaluate", "expression": "Promise.reject(new Error('broken'))"},
            {"action": "waitForSelector", "selector": "["},
        )
        self.assertEqual([line.removeprefix("error:") for line in result], [
            'Error: expected "exact text", got " exact text "',
            'Error: expected null, got "ready"',
            "Error: expected 1, got 2",
            "Error: expected one match for .missing, got 0",
            "Error: expected one match for .many, got 2",
            "Error: element cannot be clicked",
            "Error: expected an editable text input or textarea",
            'Error: expected "42", got 42',
            "Error: broken",
            "SyntaxError: invalid CSS selector",
        ])
        self.assertTrue(all(line.startswith("error:") for line in result))

    def test_wait_retries_and_expires(self):
        result = self.run_js(
            {"action": "waitForSelector", "selector": "#later", "timeoutMs": 100},
            {"action": "waitForFunction", "expression": "++ticks === 2", "timeoutMs": 100},
            {"action": "waitForSelector", "selector": "#missing", "timeoutMs": 120},
            {"action": "waitForFunction", "expression": "Promise.resolve(false)", "timeoutMs": 1},
            {"action": "waitForFunction", "expression": "ticks === 3", "timeoutMs": 50},
            {"action": "evaluate", "expression": "performance.now()"},
        )
        self.assertEqual(result, ["", "", "timeout", "timeout", "timeout", "271"])

    def test_launcher_status_and_logs(self):
        clang, broker, runner = make_stubs(str(self.base))
        Path(runner).write_text("""#!/bin/sh
set -eu
[ "$1" = 230 ] && [ "$3" = /usr/libexec/lsd ] && [ "$4" = -- ]
[ "$DXRUN_TASKTOKENS" = 1 ] && [ -z "$DXRUN_SESSION" ]
[ "${6##*/}" = wkspec ] && [ "${7##*/}" = spec-plan.json ]
[ -s "$7" ] && [ -x "$6" ]
printf 'wkspec: start step 1 navigate\n'
case "$STUB_MODE" in
  pass) printf 'wkspec: ok\n' ;;
  assertion) printf 'wkspec: FAIL step 7 assertText: expected "saved", got "pending"\nwkspec: exit 1\n' ;;
  timeout) printf 'wkspec: FAIL step 2 waitForSelector: timeout after 5 ms\nwkspec: exit 4\n' ;;
  limit) exit 124 ;;
  missing-marker) : ;;
esac
""", encoding="utf-8")
        env = {**os.environ, "INIX_CLANG": clang, "INIX_MACHBROKER": broker,
               "INIX_DARWIN_RUN": runner, "INIX_LSHOST_MACOS": str(self.base),
               "INIX_SDK_MACOSX": str(self.base), "DXRUN": str(self.base), "DXROOT": str(self.base),
               "WK749_SNAP": "require", "WK749_ORACLE": "missing.png"}
        for mode, code, message in [
            ("pass", 0, "wkspec: ok"),
            ("assertion", 1, 'step 7 assertText: expected "saved", got "pending"'),
            ("timeout", 4, "step 2 waitForSelector: timeout after 5 ms"),
            ("limit", 124, "FAIL exit 124"),
            ("missing-marker", 1, "missing completion marker"),
        ]:
            with self.subTest(mode=mode):
                out = self.base / mode
                proc = subprocess.run(
                    ["bash", HERE / "wk749_linux.sh", "--spec", EXAMPLE, out],
                    env={**env, "STUB_MODE": mode}, capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
                self.assertIn(message, proc.stdout + proc.stderr)
                self.assertIn("start step 1 navigate", (out / "run.txt").read_text())

        self.spec.write_text('{"steps":[{"action":"unknown"}]}', encoding="utf-8")
        out = self.base / "invalid"
        proc = subprocess.run(
            ["bash", HERE / "wk749_linux.sh", "--spec", self.spec, out],
            env=env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 64)
        self.assertIn("step 1: unknown action", proc.stderr)
        self.assertFalse((out / "wkspec").exists())
        self.assertFalse((out / "run.txt").exists())


if __name__ == "__main__":
    unittest.main()
