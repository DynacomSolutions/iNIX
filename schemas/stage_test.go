package schemas

import "testing"

var stageNames = []string{"sdk", "ingest", "build", "package", "sign", "distribute"}

// TestStageRequests checks each stage request schema (11.INIX-516): its example is accepted; a stray key, a wrong schema tag,
// a bad backend and every missing required key are rejected. internal/stage_test.go feeds the same examples to the Go planners.
func TestStageRequests(t *testing.T) {
	for _, st := range stageNames {
		schema := load(t, st+"-request-v1.schema.json")
		ok := func(m node) error { return check(schema, schema, m, "$") }
		if err := ok(load(t, "examples/"+st+"-request-v1.json")); err != nil {
			t.Errorf("%s: example rejected: %v", st, err)
		}
		bad := map[string]func(node){
			"stray key":    func(m node) { m["stray"] = 1 },
			"wrong schema": func(m node) { m["schema"] = "other-request-v1" },
			"bad backend":  func(m node) { m["backend"] = "windows" },
		}
		for _, r := range schema["required"].([]any) {
			k := r.(string)
			bad["missing "+k] = func(m node) { delete(m, k) }
		}
		for name, mut := range bad {
			m := load(t, "examples/"+st+"-request-v1.json")
			mut(m)
			if ok(m) == nil {
				t.Errorf("%s: %s accepted", st, name)
			}
		}
	}
}

func TestStageResult(t *testing.T) {
	schema := load(t, "stage-result-v1.schema.json")
	good := node{"stage": "build", "code": float64(1), "message": "boom", "input_sha256": "0000000000000000000000000000000000000000000000000000000000000000"}
	if err := check(schema, schema, good, "$"); err != nil {
		t.Fatal(err)
	}
	for name, mut := range map[string]func(node){
		"code 3":        func(m node) { m["code"] = float64(3) },
		"unknown stage": func(m node) { m["stage"] = "deploy" },
		"no sha":        func(m node) { delete(m, "input_sha256") },
	} {
		m := node{}
		for k, v := range good {
			m[k] = v
		}
		mut(m)
		if check(schema, schema, m, "$") == nil {
			t.Errorf("%s accepted", name)
		}
	}
}
