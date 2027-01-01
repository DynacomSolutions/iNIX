package metaltool

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func repoRoot(t *testing.T) string {
	t.Helper()
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("cannot resolve test file path")
	}
	return filepath.Clean(filepath.Join(filepath.Dir(file), "..", ".."))
}

func sha256Hex(b []byte) string {
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:])
}

func runPythonMSL(t *testing.T, srcPath, outPath, target string) ([]byte, error) {
	t.Helper()
	root := repoRoot(t)
	script := filepath.Join(root, "scripts", "appletools", "msl.py")
	args := []string{"-I", script, "compile", srcPath, outPath}
	if target != "" {
		args = append(args, target)
	}
	cmd := exec.Command("python3", args...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Logf("python msl.py stderr/stdout: %s", string(out))
		return nil, err
	}
	return os.ReadFile(outPath)
}

func TestShaderFixtureSHA256(t *testing.T) {
	root := repoRoot(t)
	shaderPath := filepath.Join(root, "apps", "inix-parity-runner", "Resources", "fixtures", "Shader.metal")
	src, err := os.ReadFile(shaderPath)
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}

	cases := []struct {
		target string
		want   string
	}{
		{"macosx", "e1e5766d9d56c07eab97728755a2650aa7f29a987f432c6af58e762734882c2b"},
		{"macosx27", "fcf138e72b0accc50f4098949a2e351a32f3d0e3d166fc91b7b9051293afd0e7"},
		{"macosx27.3", "1bb0ba674398e73ab7020c77963b7b61d5dacd1d7db2ea4090224a3ea39066cf"},
	}

	for _, tc := range cases {
		t.Run(tc.target, func(t *testing.T) {
			got, err := CompileBytes(string(src), "Shader.metal", tc.target, "")
			if err != nil {
				t.Fatalf("CompileBytes(%s) failed: %v", tc.target, err)
			}
			if h := sha256Hex(got); h != tc.want {
				tmp := t.TempDir()
				pyOut := filepath.Join(tmp, "py.metallib")
				pyBytes, pyErr := runPythonMSL(t, shaderPath, pyOut, tc.target)
				if pyErr == nil {
					firstDiff := -1
					limit := len(got)
					if len(pyBytes) < limit {
						limit = len(pyBytes)
					}
					for i := 0; i < limit; i++ {
						if got[i] != pyBytes[i] {
							firstDiff = i
							break
						}
					}
					t.Fatalf("SHA-256 mismatch for %s:\n got: %s (len %d)\nwant: %s (py len %d)\nfirst diff at byte %d",
						tc.target, h, len(got), tc.want, len(pyBytes), firstDiff)
				}
				t.Fatalf("SHA-256 mismatch for %s: got %s (len %d), want %s", tc.target, h, len(got), tc.want)
			}
		})
	}
}

func TestCrossCheckPythonMSL(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 not available")
	}

	shaders := []struct {
		name   string
		file   string
		target string
		src    string
	}{
		{
			name:   "scalar_sub_renamed",
			file:   "SubKernel.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;

kernel void diff_vec(device const float* x [[buffer(0)]],
                     device const float* y [[buffer(1)]],
                     device float* out [[buffer(2)]],
                     uint tid [[thread_position_in_grid]]) {
    out[tid] = x[tid] - y[tid];
}
`,
		},
		{
			name:   "scalar_mul_macosx",
			file:   "MulKernel.metal",
			target: "macosx",
			src: `#include <metal_stdlib>
using namespace metal;

kernel void scale_buf(device const float* a [[buffer(0)]],
                      device const float* b [[buffer(1)]],
                      device float* c [[buffer(2)]],
                      uint i [[thread_position_in_grid]]) {
    c[i] = a[i] * b[i];
}
`,
		},
		{
			name:   "scalar_div_macosx27",
			file:   "DivKernel.metal",
			target: "macosx27",
			src: `#include <metal_stdlib>
using namespace metal;

kernel void div_buf(device const float* num [[buffer(0)]],
                    device const float* den [[buffer(1)]],
                    device float* q [[buffer(2)]],
                    uint idx [[thread_position_in_grid]]) {
    q[idx] = num[idx] / den[idx];
}
`,
		},
		{
			name:   "vertex_fragment_const",
			file:   "SimpleDraw.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;

fragment float4 solid_frag() {
    return float4(1.0);
}
`,
		},
		{
			name:   "reduction_kernel",
			file:   "Reduce.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;

kernel void reduce_sum(device const float* inp [[buffer(0)]],
                       device float* out [[buffer(1)]],
                       threadgroup float* scratch [[threadgroup(0)]],
                       uint tid [[thread_index_in_threadgroup]],
                       uint gid [[threadgroup_position_in_grid]],
                       uint n [[threads_per_threadgroup]]) {
    scratch[tid] = inp[gid * n + tid];
    threadgroup_barrier(mem_flags::mem_threadgroup);
    for (uint s = n / 2; s > 0; s >>= 1) {
        if (tid < s) scratch[tid] += scratch[tid + s];
        threadgroup_barrier(mem_flags::mem_threadgroup);
    }
    if (tid == 0) out[gid] = scratch[0];
}
`,
		},
	}

	tmp := t.TempDir()
	for _, tc := range shaders {
		t.Run(tc.name, func(t *testing.T) {
			srcPath := filepath.Join(tmp, tc.file)
			pyOut := filepath.Join(tmp, tc.name+".py.metallib")
			goOut := filepath.Join(tmp, tc.name+".go.metallib")
			if err := os.WriteFile(srcPath, []byte(tc.src), 0o644); err != nil {
				t.Fatalf("write source: %v", err)
			}
			pyBytes, err := runPythonMSL(t, srcPath, pyOut, tc.target)
			if err != nil {
				t.Fatalf("python msl.py failed: %v", err)
			}
			if err := Compile(CompileOptions{
				InputPath:  srcPath,
				OutputPath: goOut,
				Target:     tc.target,
			}); err != nil {
				t.Fatalf("go Compile failed: %v", err)
			}
			goBytes, err := os.ReadFile(goOut)
			if err != nil {
				t.Fatalf("read go output: %v", err)
			}
			if !bytes.Equal(goBytes, pyBytes) {
				firstDiff := -1
				limit := len(goBytes)
				if len(pyBytes) < limit {
					limit = len(pyBytes)
				}
				for i := 0; i < limit; i++ {
					if goBytes[i] != pyBytes[i] {
						firstDiff = i
						break
					}
				}
				t.Fatalf("byte mismatch for %s: go len=%d sha=%s, py len=%d sha=%s, firstDiff=%d",
					tc.name, len(goBytes), sha256Hex(goBytes), len(pyBytes), sha256Hex(pyBytes), firstDiff)
			}
		})
	}
}

func TestMalformedInputs(t *testing.T) {
	tmp := t.TempDir()

	// Missing input file
	if err := Compile(CompileOptions{
		InputPath:  filepath.Join(tmp, "does-not-exist.metal"),
		OutputPath: filepath.Join(tmp, "out.metallib"),
		Target:     "macosx27.3",
	}); err == nil {
		t.Error("expected error for missing input file")
	}

	// Empty source
	if _, err := CompileBytes("", "empty.metal", "macosx27.3", ""); err == nil {
		t.Error("expected error for empty source")
	}

	// Syntax error
	if _, err := CompileBytes("kernel void broken( { out = ; }", "broken.metal", "macosx27.3", ""); err == nil {
		t.Error("expected error for syntax error")
	}

	// Unknown / unsupported type or body
	bad := `#include <metal_stdlib>
using namespace metal;
kernel void weird(device const double* a [[buffer(0)]],
                  device double* b [[buffer(1)]],
                  uint i [[thread_position_in_grid]]) {
    b[i] = sin(a[i]);
}
`
	if _, err := CompileBytes(bad, "weird.metal", "macosx27.3", ""); err == nil {
		t.Error("expected error for unsupported shader")
	}

	// Unsupported target
	valid := `#include <metal_stdlib>
using namespace metal;
kernel void add(device const float* a [[buffer(0)]],
                device const float* b [[buffer(1)]],
                device float* c [[buffer(2)]],
                uint i [[thread_position_in_grid]]) {
    c[i] = a[i] + b[i];
}
`
	if _, err := CompileBytes(valid, "valid.metal", "unknownos99", ""); err == nil {
		t.Error("expected error for unknown target")
	}
}

func TestPinnedShaderSHA256(t *testing.T) {
	root := repoRoot(t)
	fixtureSrc, err := os.ReadFile(filepath.Join(root, "apps", "inix-parity-runner", "Resources", "fixtures", "Shader.metal"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}

	cases := []struct {
		name   string
		file   string
		target string
		osver  string
		src    string
		want   string
	}{
		{
			name:   "fconst",
			file:   "fc.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
constant float kGain [[function_constant(0)]];
constant bool kAddOne [[function_constant(1)]];
kernel void fc_kern(device float* io [[buffer(0)]],
                    uint i [[thread_position_in_grid]]) {
    float v = io[i] * kGain;
    if (kAddOne) v += 1.0f;
    io[i] = v;
}
`,
			want: "02927b45ab96837326bd9a22212012e505ce00bc2ca2c93534f05ac123b0ad8e",
		},
		{
			name:   "argbuf",
			file:   "ab.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct Args {
    device float* data [[id(0)]];
    constant float& scale [[id(1)]];
    texture2d<float, access::read> tex [[id(2)]];
};
kernel void ab_kern(device Args& a [[buffer(0)]],
                    uint2 gid [[thread_position_in_grid]],
                    uint i [[thread_index_in_threadgroup]]) {
    a.data[i] = a.tex.read(gid).x * a.scale;
}
`,
			want: "8c7630312ac16e770d9121d120d8ca1f393e3d3a52e2f3e545733861a39873b4",
		},
		{
			name:   "vertbuf",
			file:   "vb.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct VOut { float4 pos [[position]]; float2 uv; };
vertex VOut vs_buf(uint vid [[vertex_id]], constant float4 *v [[buffer(0)]]) {
    VOut o;
    o.pos = float4(v[vid].xy, 0.0f, 1.0f);
    o.uv = v[vid].zw;
    return o;
}
`,
			want: "cdc4cb3126da13f5ed7f6e8eb76b2296065e08a4d4c46b82034a944327e485cc",
		},
		{
			name:   "sample",
			file:   "sm.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct FIn {
    float4 pos [[position]];
    float2 uv;
};
fragment float4 fs_sample(FIn in [[stage_in]],
                          texture2d<float> t [[texture(0)]],
                          sampler s [[sampler(0)]]) {
    return t.sample(s, in.uv);
}
`,
			want: "20565dfaada16fd6fa00566986cf3fcab4e7d2a37046ddb38ea67dbd36609c24",
		},
		{
			name:   "mesh",
			file:   "ms.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; };
using M = mesh<V, void, 3, 1, topology::triangle>;
[[mesh]] void ms_tri(M m, uint tid [[thread_index_in_threadgroup]]) {
    if (tid < 3) {
        V v;
        v.pos = float4(float(tid) - 1.0f, float(tid & 1), 0.0f, 1.0f);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1);
}
`,
			want: "261e125215338d46eb6f9f4f97ee809eb5e512f27417d2d0cd8c6e351630ebeb",
		},
		{
			name:   "object",
			file:   "ob.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct Payload { uint count; };
[[object]] void os_main(object_data Payload& pl [[payload]],
                        mesh_grid_properties grid,
                        uint tid [[thread_index_in_threadgroup]]) {
    if (tid == 0) {
        pl.count = 3;
        grid.set_threadgroups_per_grid(uint3(1, 1, 1));
    }
}
`,
			want: "cf7a1abbca1dd42b495dd71dd9d3108490cffdd6df36305a5cb0f30eca110cd2",
		},
		{
			name:   "iphoneos_target",
			file:   "Shader.metal",
			target: "iphoneos",
			src:    string(fixtureSrc),
			want:   "64c243b0439d8b2c5be5ce34e95f2b21206d743c0115037796c526024d37ccb2",
		},
		{
			name:   "os_version_override",
			file:   "Shader.metal",
			target: "macosx",
			osver:  "15.2",
			src:    string(fixtureSrc),
			want:   "94cd3cb9f66471b953f622a17d82153e10bdf97ade36c5447a7ddf405868d714",
		},
		{
			name:   "reduce",
			file:   "Reduce.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void reduce_sum(device const float* inp [[buffer(0)]],
                       device float* out [[buffer(1)]],
                       threadgroup float* scratch [[threadgroup(0)]],
                       uint tid [[thread_index_in_threadgroup]],
                       uint gid [[threadgroup_position_in_grid]],
                       uint n [[threads_per_threadgroup]]) {
    scratch[tid] = inp[gid * n + tid];
    threadgroup_barrier(mem_flags::mem_threadgroup);
    for (uint s = n / 2; s > 0; s >>= 1) {
        if (tid < s) scratch[tid] += scratch[tid + s];
        threadgroup_barrier(mem_flags::mem_threadgroup);
    }
    if (tid == 0) out[gid] = scratch[0];
}
`,
			want: "2b2772086ad889a797642710918ecab5713545aaa7f1ab2cc44a8298824b3593",
		},
		{
			name:   "payload_mesh",
			file:   "pm.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; };
struct Payload { uint count; };
using M = mesh<V, void, 3, 1, topology::triangle>;
[[mesh]] void ms_pl(M m, const object_data Payload& pl [[payload]], uint tid [[thread_index_in_threadgroup]]) {
    if (tid < pl.count) {
        V v;
        v.pos = float4(float(tid) - 1.0f, float(tid & 1), 0.0f, 1.0f);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1);
}
`,
			want: "c2fa8dad3ab02b8d03d66164d017268edb4e98eacfa13994dd29938e7a02b481",
		},
		{
			name:   "vertex_array",
			file:   "va.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct VOut { float4 pos [[position]]; float2 uv; };
vertex VOut vs_arr(uint vid [[vertex_id]]) {
    const float2 p[3] = { float2(-1.0f, -1.0f), float2(3.0f, -1.0f), float2(-1.0f, 3.0f) };
    VOut o;
    o.pos = float4(p[vid], 0.0f, 1.0f);
    o.uv = p[vid] * 0.5f + 0.5f;
    return o;
}
`,
			want: "01af949b3577672f640a2fb5a52f6c2b51a72271ed2f5b351057bddc724935fb",
		},
		{
			name:   "mesh_unsigned_literals",
			file:   "mu.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; };
using M = mesh<V, void, 3, 1, topology::triangle>;
[[mesh]] void ms_tri_u(M m, uint tid [[thread_index_in_threadgroup]]) {
    if (tid < 3u) {
        V v;
        v.pos = float4(float(tid) - 1.0f, float(tid & 1u), 0.0f, 1.0f);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0u) m.set_primitive_count(1u);
}
`,
			want: "29cf4fdc7712c3076e9abbd895d86ce1280204f3dcc32fb7315114ffb1544d86",
		},
		{
			name:   "object_unsigned_literals",
			file:   "ou.metal",
			target: "macosx27.3",
			src: `#include <metal_stdlib>
using namespace metal;
struct Payload { uint count; };
[[object]] void os_u(object_data Payload& pl [[payload]],
                     mesh_grid_properties grid,
                     uint tid [[thread_index_in_threadgroup]]) {
    if (tid == 0u) {
        pl.count = 3u;
        grid.set_threadgroups_per_grid(uint3(1u, 1u, 1u));
    }
}
`,
			want: "fc79215c08058d89d42b5e55636f29a929487e33f4824855420e082d9575fb62",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := CompileBytes(tc.src, tc.file, tc.target, tc.osver)
			if err != nil {
				t.Fatalf("CompileBytes(%s) failed: %v", tc.name, err)
			}
			if h := sha256Hex(got); h != tc.want {
				t.Fatalf("SHA-256 mismatch for %s:\n got: %s (len %d)\nwant: %s", tc.name, h, len(got), tc.want)
			}
		})
	}
}

func TestRegressionRejectsInvalidInputs(t *testing.T) {
	deepExpr := strings.Repeat("(", 300) + "1" + strings.Repeat(")", 300)
	cases := []struct {
		name    string
		file    string
		osver   string
		src     string
		wantSub string
	}{
		{
			name:    "fconst_uint_suffix",
			file:    "fc.metal",
			wantSub: "function_constant index",
			src: `#include <metal_stdlib>
using namespace metal;
constant float kGain [[function_constant(1u)]];
constant bool kAddOne [[function_constant(2)]];
kernel void fc_kern(device float* io [[buffer(0)]],
                    uint i [[thread_position_in_grid]]) {
    float v = io[i] * kGain;
    if (kAddOne) v += 1.0f;
    io[i] = v;
}
`,
		},
		{
			name:    "fconst_empty",
			file:    "fc.metal",
			wantSub: "missing index",
			src: `#include <metal_stdlib>
using namespace metal;
constant float kGain [[function_constant()]];
constant bool kAddOne [[function_constant(1)]];
kernel void fc_kern(device float* io [[buffer(0)]],
                    uint i [[thread_position_in_grid]]) {
    float v = io[i] * kGain;
    if (kAddOne) v += 1.0f;
    io[i] = v;
}
`,
		},
		{
			name:    "fconst_out_of_range",
			file:    "fc.metal",
			wantSub: "out of range",
			src: `#include <metal_stdlib>
using namespace metal;
constant float kGain [[function_constant(70000)]];
constant bool kAddOne [[function_constant(1)]];
kernel void fc_kern(device float* io [[buffer(0)]],
                    uint i [[thread_position_in_grid]]) {
    float v = io[i] * kGain;
    if (kAddOne) v += 1.0f;
    io[i] = v;
}
`,
		},
		{
			name:    "mesh_uint_suffix",
			file:    "ms.metal",
			wantSub: "mesh max vertex count",
			src: `#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; };
using M = mesh<V, void, 3u, 1u, topology::triangle>;
[[mesh]] void ms_tri(M m, uint tid [[thread_index_in_threadgroup]]) {
    if (tid < 3) {
        V v;
        v.pos = float4(float(tid) - 1.0f, float(tid & 1), 0.0f, 1.0f);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1);
}
`,
		},
		{
			name:    "mesh_half_literal",
			file:    "ms.metal",
			wantSub: "invalid numeric literal",
			src: `#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; };
using M = mesh<V, void, 3, 1, topology::triangle>;
[[mesh]] void ms_tri(M m, uint tid [[thread_index_in_threadgroup]]) {
    if (tid < 3) {
        V v;
        v.pos = float4(float(tid) - 0.5h, float(tid & 1), 0.0f, 1.0f);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1);
}
`,
		},
		{
			name:    "argbuf_undeclared_id",
			file:    "ab.metal",
			wantSub: "id",
			src: `#include <metal_stdlib>
using namespace metal;
struct Args {
    device float* data [[id(kData)]];
    constant float& scale [[id(1)]];
    texture2d<float, access::read> tex [[id(2)]];
};
kernel void ab_kern(device Args& a [[buffer(0)]],
                    uint2 gid [[thread_position_in_grid]],
                    uint i [[thread_index_in_threadgroup]]) {
    a.data[i] = a.tex.read(gid).x * a.scale;
}
`,
		},
		{
			name:    "argbuf_missing_id",
			file:    "ab.metal",
			wantSub: "missing [[id",
			src: `#include <metal_stdlib>
using namespace metal;
struct Args {
    device float* data;
    constant float& scale [[id(1)]];
    texture2d<float, access::read> tex [[id(2)]];
};
kernel void ab_kern(device Args& a [[buffer(0)]],
                    uint2 gid [[thread_position_in_grid]],
                    uint i [[thread_index_in_threadgroup]]) {
    a.data[i] = a.tex.read(gid).x * a.scale;
}
`,
		},
		{
			name:    "empty_buffer_attr",
			file:    "buf.metal",
			wantSub: "missing buffer index",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void add(device const float* a [[buffer]],
                device const float* b [[buffer(1)]],
                device float* c [[buffer(2)]],
                uint i [[thread_position_in_grid]]) {
    c[i] = a[i] + b[i];
}
`,
		},
		{
			name:    "unsupported_param_type_ushort",
			file:    "reduce.metal",
			wantSub: "unsupported",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void reduce_sum(device const float* inp [[buffer(0)]],
                       device float* out [[buffer(1)]],
                       threadgroup float* scratch [[threadgroup(0)]],
                       uint tid [[thread_index_in_threadgroup]],
                       uint gid [[threadgroup_position_in_grid]],
                       ushort n [[threads_per_threadgroup]]) {
    scratch[tid] = inp[gid * n + tid];
    threadgroup_barrier(mem_flags::mem_threadgroup);
    for (uint s = n / 2; s > 0; s >>= 1) {
        if (tid < s) scratch[tid] += scratch[tid + s];
        threadgroup_barrier(mem_flags::mem_threadgroup);
    }
    if (tid == 0) out[gid] = scratch[0];
}
`,
		},
		{
			name:    "duplicate_entry_names",
			file:    "dup.metal",
			wantSub: "duplicate entry",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void same(device const float* a [[buffer(0)]],
                 device const float* b [[buffer(1)]],
                 device float* c [[buffer(2)]],
                 uint i [[thread_position_in_grid]]) {
    c[i] = a[i] + b[i];
}
kernel void same(device const float* a [[buffer(0)]],
                 device const float* b [[buffer(1)]],
                 device float* c [[buffer(2)]],
                 uint i [[thread_position_in_grid]]) {
    c[i] = a[i] - b[i];
}
`,
		},
		{
			name:    "eof_in_attr_args",
			file:    "eof.metal",
			wantSub: `expected ")"`,
			src:     "kernel void f(float x [[buffer(",
		},
		{
			name:    "payload_mesh_empty_using",
			file:    "pm.metal",
			wantSub: "expected the mesh",
			src: `#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; };
struct Payload { uint count; };
using M = mesh;
[[mesh]] void ms_pl(M m, const object_data Payload& pl [[payload]], uint tid [[thread_index_in_threadgroup]]) {
    if (tid < pl.count) {
        V v;
        v.pos = float4(float(tid) - 1.0f, float(tid & 1), 0.0f, 1.0f);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1);
}
`,
		},
		{
			name:    "mesh_literal_overflow",
			file:    "ovf.metal",
			wantSub: "invalid integer literal",
			src: `#include <metal_stdlib>
using namespace metal;
struct V { float4 pos [[position]]; };
using M = mesh<V, void, 3, 1, topology::triangle>;
[[mesh]] void ms_tri(M m, uint tid [[thread_index_in_threadgroup]]) {
    if (tid < 3) {
        V v;
        v.pos = float4(float(tid) - 1.0f, float(tid & 1), 0.0f, 1.0f);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1e30);
}
`,
		},
		{
			name:    "deep_nesting_limit",
			file:    "deep.metal",
			wantSub: "depth",
			src:     "kernel void f(device float* a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a[i] = " + deepExpr + "; }",
		},
		{
			name:    "deep_nested_calls",
			file:    "deep_calls.metal",
			wantSub: "depth",
			src:     "kernel void f(device float* a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a[i] = " + strings.Repeat("g(", 300) + "a[i]" + strings.Repeat(")", 300) + "; }",
		},
		{
			name:    "deep_nested_indices",
			file:    "deep_idx.metal",
			wantSub: "depth",
			src:     "kernel void f(device float* a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a[i] = " + strings.Repeat("a[", 300) + "i" + strings.Repeat("]", 300) + "; }",
		},
		{
			name:    "os_version_negative",
			file:    "osv.metal",
			osver:   "-1.0",
			wantSub: "invalid os-version",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void add(device const float* a [[buffer(0)]],
                device const float* b [[buffer(1)]],
                device float* c [[buffer(2)]],
                uint i [[thread_position_in_grid]]) {
    c[i] = a[i] + b[i];
}
`,
		},
		{
			name:    "os_version_empty_component",
			file:    "osv.metal",
			osver:   "15..2",
			wantSub: "invalid os-version",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void add(device const float* a [[buffer(0)]],
                device const float* b [[buffer(1)]],
                device float* c [[buffer(2)]],
                uint i [[thread_position_in_grid]]) {
    c[i] = a[i] + b[i];
}
`,
		},
		{
			name:    "os_version_too_many_parts",
			file:    "osv.metal",
			osver:   "15.2.1.0",
			wantSub: "invalid os-version",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void add(device const float* a [[buffer(0)]],
                device const float* b [[buffer(1)]],
                device float* c [[buffer(2)]],
                uint i [[thread_position_in_grid]]) {
    c[i] = a[i] + b[i];
}
`,
		},
		{
			name:    "os_version_too_large",
			file:    "osv.metal",
			osver:   "70000.0",
			wantSub: "invalid os-version",
			src: `#include <metal_stdlib>
using namespace metal;
kernel void add(device const float* a [[buffer(0)]],
                device const float* b [[buffer(1)]],
                device float* c [[buffer(2)]],
                uint i [[thread_position_in_grid]]) {
    c[i] = a[i] + b[i];
}
`,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := CompileBytes(tc.src, tc.file, "macosx27.3", tc.osver)
			if err == nil {
				t.Fatalf("expected error for %s, got nil", tc.name)
			}
			if tc.wantSub != "" && !strings.Contains(err.Error(), tc.wantSub) {
				t.Fatalf("error for %s = %q, want substring %q", tc.name, err.Error(), tc.wantSub)
			}
		})
	}
}

func TestParseAllowsModerateNesting(t *testing.T) {
	nested := strings.Repeat("(", 100) + "a[i]" + strings.Repeat(")", 100)
	src := "kernel void f(device float* a [[buffer(0)]], uint i [[thread_position_in_grid]]) { a[i] = " + nested + "; }"
	if _, err := ParseMSL(src); err != nil {
		t.Fatalf("expected 100 nested parens to parse cleanly, got: %v", err)
	}
}

func TestBCWErrorPropagation(t *testing.T) {
	e := newBCWEnum(&llModule{
		namedTypes: map[string]*LLType{},
		attrGroups: map[int]string{},
		md:         map[int]llMDNode{},
	})
	_ = e.T(llNamed("does_not_exist"))
	if e.err == nil || !strings.Contains(e.err.Error(), "missing enumerated type") {
		t.Fatalf("expected missing enumerated type error, got: %v", e.err)
	}
	w := newBCWWriter(e.m, e, "test")
	if _, err := w.build(); err == nil || !strings.Contains(err.Error(), "missing enumerated type") {
		t.Fatalf("expected writer.build() to propagate enum error, got: %v", err)
	}
}

func TestAtomicWriteLeavesNoTempFilesOnFailure(t *testing.T) {
	root := repoRoot(t)
	srcPath := filepath.Join(root, "apps", "inix-parity-runner", "Resources", "fixtures", "Shader.metal")
	parentDir := t.TempDir()
	// Create a directory at the output path so os.CreateTemp succeeds and os.Rename fails.
	outDir := filepath.Join(parentDir, "existing-dir")
	if err := os.Mkdir(outDir, 0o755); err != nil {
		t.Fatalf("Mkdir: %v", err)
	}
	if err := Compile(CompileOptions{
		InputPath:  srcPath,
		OutputPath: outDir,
		Target:     "macosx27.3",
	}); err == nil {
		t.Fatal("expected error when renaming over an existing directory")
	}
	entries, err := os.ReadDir(parentDir)
	if err != nil {
		t.Fatalf("ReadDir: %v", err)
	}
	if len(entries) != 1 || entries[0].Name() != "existing-dir" {
		t.Fatalf("unexpected leftover temp files after rename failure: %v", entries)
	}
}

func TestAtomicWriteLeavesNoTempFiles(t *testing.T) {
	root := repoRoot(t)
	srcPath := filepath.Join(root, "apps", "inix-parity-runner", "Resources", "fixtures", "Shader.metal")
	outDir := filepath.Join(t.TempDir(), "nested", "out")
	outPath := filepath.Join(outDir, "Shader.metallib")

	if err := Compile(CompileOptions{
		InputPath:  srcPath,
		OutputPath: outPath,
		Target:     "macosx27.3",
	}); err != nil {
		t.Fatalf("Compile failed: %v", err)
	}
	entries, err := os.ReadDir(outDir)
	if err != nil {
		t.Fatalf("ReadDir: %v", err)
	}
	if len(entries) != 1 || entries[0].Name() != "Shader.metallib" {
		t.Fatalf("unexpected files in output dir: %v", entries)
	}
}
