package schemas

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"testing"
)

// Minimal validator for the JSON Schema subset used by evidence-v1.
// shortcut: unknown keywords are an error rather than ignored, so extend check() when the schema grows.
var annotations = map[string]bool{"$schema": true, "$id": true, "$defs": true, "title": true, "description": true}

type node = map[string]any

func check(root, s node, v any, path string) error {
	for k, sv := range s {
		var err error
		switch k {
		case "$ref":
			t := root
			for _, p := range strings.Split(strings.TrimPrefix(sv.(string), "#/"), "/") {
				t = t[p].(node)
			}
			err = check(root, t, v, path)
		case "type":
			err = checkType(sv.(string), v, path)
		case "const":
			if !reflect.DeepEqual(sv, v) {
				err = fmt.Errorf("%s: want %v, got %v", path, sv, v)
			}
		case "enum":
			err = fmt.Errorf("%s: %v not in enum", path, v)
			for _, e := range sv.([]any) {
				if reflect.DeepEqual(e, v) {
					err = nil
				}
			}
		case "pattern":
			if str, ok := v.(string); ok && !regexp.MustCompile(sv.(string)).MatchString(str) {
				err = fmt.Errorf("%s: %q does not match %s", path, str, sv)
			}
		case "minLength":
			if str, ok := v.(string); ok && float64(len(str)) < sv.(float64) {
				err = fmt.Errorf("%s: too short", path)
			}
		case "minItems":
			if a, ok := v.([]any); ok && float64(len(a)) < sv.(float64) {
				err = fmt.Errorf("%s: fewer than %v items", path, sv)
			}
		case "required":
			if o, ok := v.(node); ok {
				for _, r := range sv.([]any) {
					if _, ok := o[r.(string)]; !ok {
						return fmt.Errorf("%s: missing %q", path, r)
					}
				}
			}
		case "properties":
			if o, ok := v.(node); ok {
				for name, ps := range sv.(node) {
					if pv, ok := o[name]; ok {
						if err = check(root, ps.(node), pv, path+"."+name); err != nil {
							return err
						}
					}
				}
			}
		case "additionalProperties":
			if o, ok := v.(node); ok && sv == false {
				props, _ := s["properties"].(node)
				for name := range o {
					if _, ok := props[name]; !ok {
						return fmt.Errorf("%s: unexpected %q", path, name)
					}
				}
			}
		case "items":
			if a, ok := v.([]any); ok {
				for i, e := range a {
					if err = check(root, sv.(node), e, fmt.Sprintf("%s[%d]", path, i)); err != nil {
						return err
					}
				}
			}
		case "allOf":
			for _, sub := range sv.([]any) {
				if err = check(root, sub.(node), v, path); err != nil {
					return err
				}
			}
		case "if", "then", "else":
			if k != "if" {
				break
			}
			matched := check(root, sv.(node), v, path) == nil
			branch := "else"
			if matched {
				branch = "then"
			}
			if b, ok := s[branch].(node); ok {
				err = check(root, b, v, path)
			}
		default:
			if !annotations[k] {
				return fmt.Errorf("%s: unsupported keyword %q", path, k)
			}
		}
		if err != nil {
			return err
		}
	}
	return nil
}

func checkType(t string, v any, path string) error {
	ok := false
	switch t {
	case "object":
		_, ok = v.(node)
	case "array":
		_, ok = v.([]any)
	case "string":
		_, ok = v.(string)
	case "boolean":
		_, ok = v.(bool)
	case "integer":
		f, isNum := v.(float64)
		ok = isNum && f == float64(int64(f))
	}
	if !ok {
		return fmt.Errorf("%s: want %s", path, t)
	}
	return nil
}

func load(t *testing.T, file string) node {
	b, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	var n node
	if err := json.Unmarshal(b, &n); err != nil {
		t.Fatal(file, err)
	}
	return n
}

func TestExamples(t *testing.T) {
	schema := load(t, "evidence-v1.schema.json")
	if err := check(schema, schema, load(t, "examples/valid.json"), "$"); err != nil {
		t.Errorf("valid example rejected: %v", err)
	}
	if err := check(schema, schema, load(t, "examples/invalid.json"), "$"); err == nil {
		t.Error("invalid example accepted")
	} else {
		t.Log("invalid example rejected:", err)
	}
}

// TestCoverageManifest checks examples/shared-core/coverage.json against coverage-v1 and runs the
// semantic validator (assertions exist, statuses match builds) with its self-test.
func TestCoverageManifest(t *testing.T) {
	schema := load(t, "coverage-v1.schema.json")
	m := load(t, "../examples/shared-core/coverage.json")
	if err := check(schema, schema, m, "$"); err != nil {
		t.Fatalf("manifest rejected: %v", err)
	}
	caps := m["capabilities"].([]any)
	delete(caps[0].(node), "assertions")
	if err := check(schema, schema, m, "$"); err == nil {
		t.Error("capability without assertions accepted")
	}
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 not found")
	}
	for _, args := range [][]string{{}, {"--self-test"}} {
		out, err := exec.Command("python3", append([]string{"-I", "../scripts/coverage/validate.py"}, args...)...).CombinedOutput()
		if err != nil {
			t.Errorf("validate.py %v: %v\n%s", args, err, out)
		}
	}
}

// TestEvidenceRecords validates every committed evidence record against evidence-v1.
func TestEvidenceRecords(t *testing.T) {
	schema := load(t, "evidence-v1.schema.json")
	files, _ := filepath.Glob("../docs/research/evidence/*.json")
	for _, f := range files {
		if err := check(schema, schema, load(t, f), "$"); err != nil {
			t.Errorf("%s: %v", f, err)
		}
	}
}

// TestOracles covers the optional oracles array: reference output from the macOS VM runner.
func TestOracles(t *testing.T) {
	schema := load(t, "evidence-v1.schema.json")
	oracle := func() node {
		return node{"id": "actool", "role": "reference-only", "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/39031122519",
			"workflow": ".github/workflows/actool-oracle.yml", "runner": "mac-vm-apple",
			"xcode":   node{"version": "26.0", "build": "17A324"},
			"tools":   []any{node{"name": "actool", "version": "24127"}},
			"outputs": []any{node{"path": "examples/asset-oracle/x.json", "sha256": strings.Repeat("a", 64)}}}
	}
	with := func(mut func(o node)) error {
		rec := load(t, "examples/valid.json")
		o := oracle()
		mut(o)
		rec["oracles"] = []any{o}
		return check(schema, schema, rec, "$")
	}
	if err := with(func(node) {}); err != nil {
		t.Errorf("valid oracle rejected: %v", err)
	}
	for name, mut := range map[string]func(o node){
		"build role":      func(o node) { o["role"] = "compile" },
		"build stage key": func(o node) { o["stage"] = "compile" },
		"other runner":    func(o node) { o["runner"] = "linux-x86_64" },
		"missing hash":    func(o node) { o["outputs"] = []any{node{"path": "x"}} },
		"bad hash":        func(o node) { o["outputs"] = []any{node{"path": "x", "sha256": "abc"}} },
		"no outputs":      func(o node) { o["outputs"] = []any{} },
		"no tools":        func(o node) { delete(o, "tools") },
		"bad run url":     func(o node) { o["run_url"] = "https://example.com/run/1" },
	} {
		if with(mut) == nil {
			t.Errorf("oracle with %s accepted", name)
		}
	}
	rec := load(t, "examples/valid.json")
	rec["oracles"] = []any{}
	if err := check(schema, schema, rec, "$"); err != nil {
		t.Errorf("empty oracles rejected: %v", err)
	}
	if in := rec["inputs"].([]any); len(in) > 0 {
		in[0].(node)["produced_on"] = "mac-vm-apple"
		if check(schema, schema, rec, "$") == nil {
			t.Error("oracle output accepted as an input")
		}
	}
}
