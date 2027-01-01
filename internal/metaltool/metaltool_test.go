package metaltool

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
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
