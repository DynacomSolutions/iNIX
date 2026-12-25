package cmd

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// The test binary re-runs itself as the inix CLI, so exit codes are the real process exit codes.
func TestMain(m *testing.M) {
	if os.Getenv("INIX_TEST_CLI") == "1" {
		os.Exit(Main(os.Args[1:]))
	}
	os.Exit(m.Run())
}

func cli(t *testing.T, args ...string) (int, map[string]any) {
	t.Helper()
	repo, _ := filepath.Abs("..")
	c := exec.Command(os.Args[0], args...)
	c.Env = append(os.Environ(), "INIX_TEST_CLI=1", "INIX_REPO="+repo)
	out, err := c.Output()
	code := 0
	if ee, ok := err.(*exec.ExitError); ok {
		code = ee.ExitCode()
	} else if err != nil {
		t.Fatal(err)
	}
	var doc map[string]any
	json.Unmarshal(out, &doc)
	return code, doc
}

// Every stage subcommand: no --request is a usage error (2) and prints a result document naming the stage. ingest also runs the real script for 0 and 1.
func TestSubcommandExitCodes(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 not found")
	}
	for _, st := range []string{"sdk", "ingest", "build", "package", "sign", "distribute"} {
		code, doc := cli(t, st)
		if code != 2 || doc["stage"] != st || doc["code"] != float64(2) {
			t.Errorf("%s without --request: exit %d doc %v", st, code, doc)
		}
	}
	d := t.TempDir()
	req := func(project string) string {
		p := filepath.Join(d, "req.json")
		b, _ := json.Marshal(map[string]any{"schema": "ingest-request-v1", "project": project, "out": filepath.Join(d, "plan.json")})
		os.WriteFile(p, b, 0o644)
		return p
	}
	fixture, _ := filepath.Abs("../examples/xcodeproj-fixtures/App.xcodeproj")
	if code, doc := cli(t, "ingest", "--request", req(fixture)); code != 0 || doc["input_sha256"] == "" {
		t.Errorf("real ingest: exit %d doc %v", code, doc)
	}
	if code, doc := cli(t, "ingest", "--request", req(filepath.Join(d, "missing.xcodeproj")), "--out", filepath.Join(d, "res.json")); code != 1 || doc["message"] == nil {
		t.Errorf("ingest of a missing project: exit %d doc %v", code, doc)
	} else if _, err := os.Stat(filepath.Join(d, "res.json")); err != nil {
		t.Error("--out not written on failure")
	}
	if code, _ := cli(t, "build", "--request", filepath.Join(d, "nope.json")); code != 2 {
		t.Errorf("build with a missing request file: exit %d", code)
	}
	if code, _ := cli(t, "ingest", "--bogus"); code != 2 {
		t.Errorf("unknown flag: exit %d", code)
	}
}
