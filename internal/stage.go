package internal

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

// Stage exit codes, as scripts/runner/run.py: 0 pass, 1 stage failure, 2 bad input or missing tool.
const (
	ExitOK    = 0
	ExitFail  = 1
	ExitUsage = 2
)

const (
	BackendLinux    = "linux"
	BackendMacosSSH = "macos-ssh"
)

// StageResult is the one JSON document a stage writes, on success and on failure (schemas/stage-result-v1.schema.json).
type StageResult struct {
	Stage       string            `json:"stage"`
	Code        int               `json:"code"`
	Message     string            `json:"message,omitempty"`
	InputSHA256 string            `json:"input_sha256"`
	Outputs     map[string]string `json:"outputs,omitempty"`
}

type usageError string

func (u usageError) Error() string { return string(u) }

func usagef(f string, a ...any) error { return usageError(fmt.Sprintf(f, a...)) }

// plan is what a stage will run: the script steps, the files they must leave, and stages to chain after them.
type plan struct {
	steps   [][]string
	outputs map[string]string
	then    []followUp
}

type followUp struct {
	stage string
	req   map[string]any
	reqFn func() (map[string]any, error) // set: the request is made after the steps ran, from what they wrote (3.INIX-555)
}

type common struct {
	Schema  string `json:"schema"`
	Backend string `json:"backend"`
}

var stagePlanners = map[string]func(raw []byte, base string) (*plan, error){
	"sdk": planSDK, "ingest": planIngest, "build": planBuild, "package": planPackage, "sign": planSign, "distribute": planDistribute,
}

// StageNames lists the stage subcommands.
var StageNames = []string{"sdk", "ingest", "build", "package", "sign", "distribute"}

// RepoRoot finds the checkout that holds scripts/: $INIX_REPO, else the nearest parent of the working directory.
func RepoRoot() (string, error) {
	if r := os.Getenv("INIX_REPO"); r != "" {
		return filepath.Abs(r)
	}
	d, _ := os.Getwd()
	for ; d != filepath.Dir(d); d = filepath.Dir(d) {
		if _, err := os.Stat(filepath.Join(d, "scripts", "runner", "run.py")); err == nil {
			return d, nil
		}
	}
	return "", usagef("cannot find the iNIX scripts/ directory; set INIX_REPO")
}

// RunStage runs one stage from a request file and returns its result. The Code is the process exit code.
func RunStage(stage, requestPath string) StageResult {
	res := StageResult{Stage: stage}
	raw, err := os.ReadFile(requestPath)
	if err != nil {
		return fail(res, ExitUsage, err)
	}
	sum := sha256.Sum256(raw)
	res.InputSHA256 = hex.EncodeToString(sum[:])
	repo, err := RepoRoot()
	if err != nil {
		return fail(res, ExitUsage, err)
	}
	abs, _ := filepath.Abs(requestPath)
	return execStage(res, raw, filepath.Dir(abs), repo)
}

func execStage(res StageResult, raw []byte, base, repo string) StageResult {
	planner, ok := stagePlanners[res.Stage]
	if !ok {
		return fail(res, ExitUsage, usagef("unknown stage %q", res.Stage))
	}
	var c common
	if err := json.Unmarshal(raw, &c); err != nil {
		return fail(res, ExitUsage, usagef("request is not JSON: %v", err))
	}
	if want := res.Stage + "-request-v1"; c.Schema != want {
		return fail(res, ExitUsage, usagef("schema must be %q, got %q", want, c.Schema))
	}
	switch c.Backend {
	case "", BackendLinux:
	case BackendMacosSSH:
		return fail(res, ExitUsage, usagef("backend macos-ssh is removed and not Linux-native; use backend linux"))
	default:
		return fail(res, ExitUsage, usagef("unknown backend %q (linux or macos-ssh)", c.Backend))
	}
	p, err := planner(raw, base)
	if err != nil {
		return fail(res, ExitUsage, err)
	}
	for _, s := range p.steps {
		argv := append([]string{}, s...)
		if argv[0] == "python3" {
			argv = append([]string{"python3", "-I"}, argv[1:]...)
			argv[2] = filepath.Join(repo, argv[2])
		}
		cmd := exec.Command(argv[0], argv[1:]...)
		cmd.Dir = repo
		var out bytes.Buffer
		cmd.Stdout, cmd.Stderr = &out, &out
		if err := cmd.Run(); err != nil {
			var ee *exec.ExitError
			if !errors.As(err, &ee) {
				return fail(res, ExitUsage, usagef("cannot run %s: %v", argv[0], err))
			}
			return fail(res, ExitFail, fmt.Errorf("%s exited %d: %s", scriptName(argv), ee.ExitCode(), tail(out.String())))
		}
	}
	for k, f := range p.outputs {
		if _, err := os.Stat(f); err != nil {
			return fail(res, ExitFail, fmt.Errorf("stage ran but its %s output %s is missing", k, f))
		}
	}
	res.Outputs = p.outputs
	for _, f := range p.then {
		req := f.req
		if f.reqFn != nil {
			var err error
			if req, err = f.reqFn(); err != nil {
				return fail(res, ExitFail, err)
			}
		}
		b, _ := json.Marshal(req)
		sub := execStage(StageResult{Stage: f.stage, InputSHA256: res.InputSHA256}, b, base, repo)
		if sub.Code != ExitOK {
			return sub
		}
		for k, v := range sub.Outputs {
			res.Outputs[f.stage+"."+k] = v
		}
	}
	return res
}

func fail(res StageResult, code int, err error) StageResult {
	res.Code, res.Message = code, err.Error()
	return res
}

func tail(s string) string {
	s = strings.TrimSpace(s)
	if len(s) > 1500 {
		s = "..." + s[len(s)-1500:]
	}
	return s
}

// resolve makes a request path absolute against the request file's directory.
func resolve(base, p string) string {
	if p == "" || filepath.IsAbs(p) {
		return p
	}
	return filepath.Join(base, p)
}

func orEnv(v, env string) string {
	if v == "" {
		return os.Getenv(env)
	}
	return v
}

func strict(raw []byte, v any) error {
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if err := d.Decode(v); err != nil {
		return usagef("invalid request: %v", err)
	}
	return nil
}

func need(pairs ...string) error {
	for i := 0; i < len(pairs); i += 2 {
		if pairs[i+1] == "" {
			return usagef("%s is required", pairs[i])
		}
	}
	return nil
}

func scriptName(argv []string) string {
	if argv[0] == "python3" {
		return filepath.Base(argv[2])
	}
	return argv[0]
}
