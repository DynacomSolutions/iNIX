package schemas

import (
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// TestRunnerResults validates the committed runner results against runner-results-v1, rejects mutants,
// and has the collector (scripts/runner/run.py check) reject a hand-edited copy.
func TestRunnerResults(t *testing.T) {
	schema := load(t, "runner-results-v1.schema.json")
	files, _ := filepath.Glob("../docs/research/artifacts/inix-051-results.json")
	if len(files) != 1 {
		t.Fatal("docs/research/artifacts/inix-051-results.json not found")
	}
	// 10.INIX-182: the toolchain run on a host with the Xcode 27.0 SDKs is held to the same schema and collector.
	toolchain := "../docs/research/artifacts/inix-182-results.json"
	if err := check(schema, schema, load(t, toolchain), "$"); err != nil {
		t.Fatalf("toolchain results rejected: %v", err)
	}
	// 10.INIX-408: the macOS run is a second file of the same schema; merged with the Linux file it has no skipped cell.
	linux := "../docs/research/artifacts/inix-408-linux-results.json"
	macs := []string{"../docs/research/artifacts/inix-408-mac-results.json", "../docs/research/artifacts/inix-408-mac-oldos-results.json"}
	for _, f := range append([]string{linux}, macs...) {
		if err := check(schema, schema, load(t, f), "$"); err != nil {
			t.Fatalf("%s rejected: %v", f, err)
		}
	}
	with := func(mut func(d node)) error {
		d := load(t, files[0])
		mut(d)
		return check(schema, schema, d, "$")
	}
	if err := with(func(node) {}); err != nil {
		t.Fatalf("committed results rejected: %v", err)
	}
	cell := func(d node, i int) node { return d["cells"].([]any)[i].(node) }
	for name, mut := range map[string]func(d node){
		"extra key":         func(d node) { d["note"] = "x" },
		"no digest":         func(d node) { delete(d, "digest") },
		"bad status":        func(d node) { cell(d, 0)["status"] = "ok" },
		"bad hash":          func(d node) { cell(d, 0)["output_sha256"] = "abc" },
		"no cells":          func(d node) { d["cells"] = []any{} },
		"skipped no reason": func(d node) { cell(d, 0)["status"] = "skipped"; delete(cell(d, 0), "reason") },
		"windows host":      func(d node) { d["host"].(node)["os"] = "Windows" },
	} {
		if with(mut) == nil {
			t.Errorf("results with %s accepted", name)
		}
	}
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 not found")
	}
	if out, err := exec.Command("python3", "-I", "../scripts/runner/run.py", "check", files[0]).CombinedOutput(); err != nil {
		t.Errorf("collector rejected committed results: %v\n%s", err, out)
	}
	// The run was strict and the five apple-runtime cells cannot run on Linux, so the collector must name exactly those and call the file consistent.
	out, _ := exec.Command("python3", "-I", "../scripts/runner/run.py", "check", toolchain).CombinedOutput()
	failed := regexp.MustCompile(`(?m)^FAIL cell (\S+)$`).FindAllStringSubmatch(string(out), -1)
	want := "ios-sim-lifecycle-api tvos-sim-lifecycle-api visionos-sim-api watchos-sim-lifecycle-api macos-native-lifecycle-api"
	got := ""
	for _, m := range failed {
		got += " " + m[1]
	}
	if strings.TrimSpace(got) != want || !strings.Contains(string(out), ": consistent (") {
		t.Errorf("collector on toolchain results: failed cells %q, output:\n%s", got, out)
	}
	// 10.INIX-408: the strict Linux run plus the two macOS files has no failed and no skipped cell.
	args := []string{"-I", "../scripts/runner/run.py", "check", linux, "--merge", macs[0], "--merge", macs[1]}
	if out, err := exec.Command("python3", args...).CombinedOutput(); err != nil || !strings.Contains(string(out), "merged: 201 cells, pass 201, fail 0, skipped 0") {
		t.Errorf("merged check: %v\n%s", err, out)
	}
	if out, err := exec.Command("python3", "-I", "../scripts/runner/selftest.py").CombinedOutput(); err != nil {
		t.Errorf("runner selftest: %v\n%s", err, out)
	}
}
