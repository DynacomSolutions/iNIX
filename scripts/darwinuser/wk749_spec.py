#!/usr/bin/env python3
"""Validate a declarative WKWebView spec and prepare its native runner plan."""

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


FIELDS = {
    "navigate": (),
    "waitForSelector": ("selector",),
    "waitForFunction": ("expression",),
    "evaluate": ("expression",),
    "assertText": ("selector", "expect"),
    "assertAttribute": ("selector", "attribute", "expect"),
    "assertCount": ("selector", "expect"),
    "click": ("selector",),
    "fill": ("selector", "value"),
    "snapshot": ("path",),
}

DEFAULT_TIMEOUTS = {"navigate": 60000, "snapshot": 90000}
MAX_TIMEOUT_MS = 210000

# Passed as a function body to WKWebView.callAsyncJavaScript. Values from the
# spec travel as WebKit arguments. Only the explicit expression is executable.
DOM_SCRIPT = """
const matches = () => document.querySelectorAll(step.selector);
function element() {
    const nodes = matches();
    if (nodes.length !== 1) {
        throw new Error(`expected one match for ${step.selector}, got ${nodes.length}`);
    }
    return nodes[0];
}
function assertEqual(actual) {
    if (actual !== step.expect) {
        throw new Error(`expected ${JSON.stringify(step.expect)}, got ${JSON.stringify(actual)}`);
    }
}
async function waitFor(condition) {
    const deadline = performance.now() + step.timeoutMs;
    for (;;) {
        const ready = await condition();
        const remaining = deadline - performance.now();
        if (remaining <= 0) return "timeout";
        if (ready) return "";
        await new Promise(resolve => setTimeout(resolve, Math.min(50, remaining)));
    }
}
try {
    switch (step.action) {
        case "waitForSelector":
            return await waitFor(() => matches().length > 0);
        case "waitForFunction":
            return await waitFor(expression);
        case "evaluate": {
            const value = await expression();
            if (step.assert) assertEqual(value);
            return JSON.stringify(value) ?? "undefined";
        }
        case "assertText":
            assertEqual(element().textContent);
            break;
        case "assertAttribute":
            assertEqual(element().getAttribute(step.attribute));
            break;
        case "assertCount":
            assertEqual(matches().length);
            break;
        case "click": {
            const target = element();
            if (typeof target.click !== "function" || target.matches(":disabled")) {
                throw new Error("element cannot be clicked");
            }
            target.click();
            break;
        }
        case "fill": {
            const target = element();
            const input = target instanceof HTMLInputElement
                && ["text", "search", "url", "tel", "email", "password"].includes(target.type);
            if ((!input && !(target instanceof HTMLTextAreaElement))
                || target.readOnly || target.matches(":disabled")) {
                throw new Error("expected an editable text input or textarea");
            }
            target.focus();
            const prototype = input ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
            Object.getOwnPropertyDescriptor(prototype, "value").set.call(target, step.value);
            target.dispatchEvent(new Event("input", {bubbles: true, composed: true}));
            target.dispatchEvent(new Event("change", {bubbles: true}));
            break;
        }
    }
    return "";
} catch (error) {
    return "error:" + String(error);
}
"""


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def finite_number(token):
    number = float(token)
    if abs(number) == float("inf") or number != number:
        raise ValueError(f"non-finite JSON number {token!r}")
    return number


def prepare_step(step, spec_dir, out_dir, snapshots):
    if not isinstance(step, dict) or not isinstance(action := step.get("action"), str):
        raise ValueError("expected an object with an action")
    if action not in FIELDS:
        raise ValueError(f"unknown action {action!r}")
    required = set(FIELDS[action])
    optional = {"action", "timeoutMs"}
    if action == "evaluate":
        optional.add("expect")
    if action == "navigate":
        sources = step.keys() & {"html", "file", "url"}
        if len(sources) != 1:
            raise ValueError("navigate requires exactly one of html, file or url")
        required.update(sources)
    missing = required - step.keys()
    extra = step.keys() - required - optional
    if missing or extra:
        raise ValueError(f"missing fields {sorted(missing)}, unexpected fields {sorted(extra)}")

    timeout = step.get("timeoutMs", DEFAULT_TIMEOUTS.get(action, 5000))
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT_MS:
        raise ValueError(f"timeoutMs must be an integer from 1 to {MAX_TIMEOUT_MS}")
    for key, value in step.items():
        if key in {"action", "timeoutMs", "expect"}:
            continue
        if not isinstance(value, str) or (key not in {"html", "value"} and not value.strip()):
            raise ValueError(f"{key} must be a string" + ("" if key in {"html", "value"} else " with content"))
        value.encode("utf-8")  # Reject lone surrogate characters before crossing into WebKit.
    expect = step.get("expect")
    if action == "assertText" and not isinstance(expect, str):
        raise ValueError("assertText expect must be a string")
    if action == "assertAttribute" and expect is not None and not isinstance(expect, str):
        raise ValueError("assertAttribute expect must be a string or null")
    if action == "assertCount" and (type(expect) is not int or not 0 <= expect <= 2**53 - 1):
        raise ValueError("assertCount expect must be a non-negative JavaScript safe integer")
    if action == "evaluate" and type(expect) not in {str, int, float, bool, type(None)}:
        raise ValueError("evaluate expect must be a JSON primitive")
    if type(expect) is int and abs(expect) > 2**53 - 1:
        raise ValueError("expect exceeds the JavaScript safe integer range")
    if isinstance(expect, str):
        expect.encode("utf-8")

    step = {**step, "timeoutMs": timeout}
    if action == "snapshot":
        name = step["path"]
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*\.png", name):
            raise ValueError("snapshot path must be a PNG filename in the output directory")
        if name in snapshots:
            raise ValueError(f"duplicate snapshot path {name!r}")
        snapshots.add(name)
        step["path"] = str(out_dir / name)
    elif action == "navigate":
        if "file" in step:
            page = (spec_dir / step["file"]).resolve(strict=True)
            if not page.is_file():
                raise ValueError("file must name a local HTML file")
            step["file"] = str(page)
        if "url" in step:
            url = urlsplit(step["url"])
            if url.scheme not in {"http", "https"} or not url.hostname or re.search(r"\s", step["url"]):
                raise ValueError("url must be an absolute HTTP or HTTPS URL")
    else:
        expression = step.pop("expression", None)
        step["assert"] = "expect" in step
        step["script"] = DOM_SCRIPT
        if expression is not None:
            step["script"] = (
                f"return await (async (expression) => {{\n{DOM_SCRIPT}\n}})"
                f"(async () => (\n{expression}\n));"
            )
    return step


def prepare_plan(spec_file, out_dir):
    spec = json.loads(
        spec_file.read_text(encoding="utf-8"), object_pairs_hook=unique_object,
        parse_float=finite_number, parse_constant=finite_number,
    )
    if not isinstance(spec, dict) or set(spec) != {"steps"}:
        raise ValueError("expected an object containing only steps")
    steps = spec["steps"]
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps must be a non-empty array")

    snapshots = set()
    plan = []
    for index, step in enumerate(steps, 1):
        try:
            plan.append(prepare_step(step, spec_file.parent, out_dir, snapshots))
        except (ValueError, OSError, RuntimeError) as error:
            raise ValueError(f"step {index}: {error}") from error
    if plan[0]["action"] != "navigate":
        raise ValueError("step 1: the spec must start with navigate")
    return plan


def main():
    if len(sys.argv) != 3:
        print("usage: wk749_spec.py SPEC.json OUT_DIR", file=sys.stderr)
        return 64
    spec_file, out_dir = (Path(arg).absolute() for arg in sys.argv[1:])
    try:
        plan = prepare_plan(spec_file, out_dir)
        (out_dir / "spec-plan.json").write_text(json.dumps(plan) + "\n", encoding="utf-8")
    except (ValueError, OSError, RecursionError) as error:
        print(f"wkspec: invalid spec or output: {error}", file=sys.stderr)
        return 64
    return 0


if __name__ == "__main__":
    sys.exit(main())
