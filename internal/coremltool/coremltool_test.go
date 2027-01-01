package coremltool

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"io/fs"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"testing"
)

const tinyMLModelExpectedSHA = "c312e5f6234e449044ffc876e900d0579550929300255e94c06311b05bd38fbe"

func dirSHA256(t *testing.T, root string) string {
	t.Helper()
	var rels []string
	err := filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		rel, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		rels = append(rels, filepath.ToSlash(rel))
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	sort.Strings(rels)
	h := sha256.New()
	for _, rel := range rels {
		h.Write([]byte(rel))
		h.Write([]byte{0})
		data, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(rel)))
		if err != nil {
			t.Fatal(err)
		}
		h.Write(data)
	}
	return hex.EncodeToString(h.Sum(nil))
}

func assertDirsByteIdentical(t *testing.T, wantDir, gotDir string) {
	t.Helper()
	listFiles := func(root string) []string {
		var rels []string
		if err := filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if !d.IsDir() {
				rel, err := filepath.Rel(root, path)
				if err != nil {
					return err
				}
				rels = append(rels, filepath.ToSlash(rel))
			}
			return nil
		}); err != nil {
			t.Fatal(err)
		}
		sort.Strings(rels)
		return rels
	}
	wantFiles := listFiles(wantDir)
	gotFiles := listFiles(gotDir)
	if len(wantFiles) != len(gotFiles) {
		t.Fatalf("file count mismatch:\nwant=%v\ngot=%v", wantFiles, gotFiles)
	}
	for i := range wantFiles {
		if wantFiles[i] != gotFiles[i] {
			t.Fatalf("file list mismatch:\nwant=%v\ngot=%v", wantFiles, gotFiles)
		}
		wb, err := os.ReadFile(filepath.Join(wantDir, filepath.FromSlash(wantFiles[i])))
		if err != nil {
			t.Fatal(err)
		}
		gb, err := os.ReadFile(filepath.Join(gotDir, filepath.FromSlash(gotFiles[i])))
		if err != nil {
			t.Fatal(err)
		}
		if !bytes.Equal(wb, gb) {
			t.Fatalf("byte mismatch in %s:\nwant (%d bytes): %q\ngot  (%d bytes): %q", wantFiles[i], len(wb), string(wb), len(gb), string(gb))
		}
	}
}

func runPythonCoreML(t *testing.T, inputPath, outDir, xcodeVer string) {
	t.Helper()
	script := filepath.Join("..", "..", "scripts", "appletools", "coreml.py")
	cmd := exec.Command("python3", "-I", script, inputPath, outDir)
	env := os.Environ()
	if xcodeVer != "" {
		env = append(env, "INIX_COREML_XCODE="+xcodeVer)
	}
	cmd.Env = env
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("python coreml.py failed: %v\n%s", err, out)
	}
}

// ---- protobuf builder helpers for synthetic tests ----

func pbVarint(v uint64) []byte {
	var buf [10]byte
	n := binary.PutUvarint(buf[:], v)
	return buf[:n]
}

func pbTag(field uint64, wire uint8) []byte {
	return pbVarint((field << 3) | uint64(wire))
}

func pbUint(field uint64, v uint64) []byte {
	return append(pbTag(field, 0), pbVarint(v)...)
}

func pbBytes(field uint64, b []byte) []byte {
	out := pbTag(field, 2)
	out = append(out, pbVarint(uint64(len(b)))...)
	return append(out, b...)
}

func pbStr(field uint64, s string) []byte {
	return pbBytes(field, []byte(s))
}

func pbJoin(parts ...[]byte) []byte {
	var out []byte
	for _, p := range parts {
		out = append(out, p...)
	}
	return out
}

func pbFeature(name string, shape []uint64, dtype uint64) []byte {
	var packedShape []byte
	for _, d := range shape {
		packedShape = append(packedShape, pbVarint(d)...)
	}
	ma := pbJoin(pbBytes(1, packedShape), pbUint(2, dtype))
	ft := pbBytes(5, ma)
	return pbJoin(pbStr(1, name), pbBytes(3, ft))
}

func pbFloat32s(vals ...float32) []byte {
	out := make([]byte, 4*len(vals))
	for i, v := range vals {
		binary.LittleEndian.PutUint32(out[i*4:], math.Float32bits(v))
	}
	return out
}

func buildSyntheticNN(nIn, nMid, nOut uint64, withBias, withRelu bool) []byte {
	desc := pbJoin(
		pbBytes(1, pbFeature("x", []uint64{nIn}, doubleType)),
		pbBytes(10, pbFeature("y", []uint64{nOut}, doubleType)),
	)
	makeIP := func(name, inName, outName string, inDim, outDim uint64, bias bool) []byte {
		wVals := make([]float32, inDim*outDim)
		for i := range wVals {
			wVals[i] = float32(i+1) * 0.25
		}
		ipParts := [][]byte{
			pbUint(1, inDim),
			pbUint(2, outDim),
		}
		if bias {
			ipParts = append(ipParts, pbUint(10, 1))
		}
		ipParts = append(ipParts, pbBytes(20, pbBytes(1, pbFloat32s(wVals...))))
		if bias {
			bVals := make([]float32, outDim)
			for i := range bVals {
				bVals[i] = float32(i) * 0.5
			}
			ipParts = append(ipParts, pbBytes(21, pbBytes(1, pbFloat32s(bVals...))))
		}
		return pbJoin(pbStr(1, name), pbStr(2, inName), pbStr(3, outName), pbBytes(140, pbJoin(ipParts...)))
	}
	var layers [][]byte
	if nMid == 0 {
		layers = append(layers, makeIP("dense", "x", "y", nIn, nOut, withBias))
	} else {
		midOut := "r0"
		if withRelu {
			layers = append(layers, makeIP("dense0", "x", "h0", nIn, nMid, withBias))
			layers = append(layers, pbJoin(pbStr(1, "relu0"), pbStr(2, "h0"), pbStr(3, midOut), pbBytes(130, pbBytes(10, nil))))
		} else {
			layers = append(layers, makeIP("dense0", "x", midOut, nIn, nMid, withBias))
		}
		layers = append(layers, makeIP("dense1", midOut, "y", nMid, nOut, withBias))
	}
	nn := pbJoin()
	for _, l := range layers {
		nn = append(nn, pbBytes(1, l)...)
	}
	return pbJoin(pbUint(1, 1), pbBytes(2, desc), pbBytes(500, nn))
}

func TestTinyMLModelExactOracleDigestAndParity(t *testing.T) {
	fixture := filepath.Join("..", "..", "apps", "inix-parity-runner", "Resources", "fixtures", "Tiny.mlmodel")
	tmp := t.TempDir()
	goOut := filepath.Join(tmp, "go")
	pyOut := filepath.Join(tmp, "py")

	if err := Compile(CompileOptions{InputPath: fixture, OutputDir: goOut, XcodeVer: "27"}); err != nil {
		t.Fatalf("Compile failed: %v", err)
	}
	runPythonCoreML(t, fixture, pyOut, "27")

	goBundle := filepath.Join(goOut, "Tiny.mlmodelc")
	pyBundle := filepath.Join(pyOut, "Tiny.mlmodelc")
	assertDirsByteIdentical(t, pyBundle, goBundle)

	gotSHA := dirSHA256(t, goBundle)
	if gotSHA != tinyMLModelExpectedSHA {
		t.Fatalf("Tiny.mlmodelc SHA-256 mismatch: got %s, want %s", gotSHA, tinyMLModelExpectedSHA)
	}
}

func TestSyntheticNeuralNetworksByteParityWithPython(t *testing.T) {
	cases := []struct {
		name     string
		nIn      uint64
		nMid     uint64
		nOut     uint64
		withBias bool
		withRelu bool
	}{
		{name: "SingleNoBias", nIn: 3, nMid: 0, nOut: 2, withBias: false, withRelu: false},
		{name: "SingleWithBias", nIn: 4, nMid: 0, nOut: 3, withBias: true, withRelu: false},
		{name: "TwoLayerWithBiasRelu", nIn: 4, nMid: 5, nOut: 2, withBias: true, withRelu: true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			tmp := t.TempDir()
			inPath := filepath.Join(tmp, tc.name+".mlmodel")
			if err := os.WriteFile(inPath, buildSyntheticNN(tc.nIn, tc.nMid, tc.nOut, tc.withBias, tc.withRelu), 0o644); err != nil {
				t.Fatal(err)
			}
			goOut := filepath.Join(tmp, "go")
			pyOut := filepath.Join(tmp, "py")
			if err := Compile(CompileOptions{InputPath: inPath, OutputDir: goOut, XcodeVer: "27"}); err != nil {
				t.Fatalf("Compile failed: %v", err)
			}
			runPythonCoreML(t, inPath, pyOut, "27")
			assertDirsByteIdentical(t, filepath.Join(pyOut, tc.name+".mlmodelc"), filepath.Join(goOut, tc.name+".mlmodelc"))
		})
	}
}

func TestMLProgramPackageParityWithPython(t *testing.T) {
	buildTensorType := func(dims ...uint64) []byte {
		var parts [][]byte
		parts = append(parts, pbUint(1, milFP32))
		for _, d := range dims {
			parts = append(parts, pbBytes(3, pbBytes(1, pbUint(1, d))))
		}
		return pbBytes(1, pbJoin(parts...))
	}
	buildStrAttr := func(key, val string) []byte {
		// Map entry: key (field 1), value (field 2) -> Value.immediateValue (field 3) -> tensor (field 1) -> strings (field 4) -> values (field 1)
		sVal := pbBytes(3, pbBytes(1, pbBytes(4, pbStr(1, val))))
		return pbJoin(pbStr(1, key), pbBytes(2, sVal))
	}
	buildNamedArg := func(key, name string) []byte {
		return pbJoin(pbStr(1, key), pbBytes(2, pbBytes(1, pbStr(1, name))))
	}
	buildBlobConstOp := func(name string, dims []uint64, path string, offset uint64) []byte {
		blobVal := pbBytes(5, pbJoin(pbStr(1, path), pbUint(2, offset)))
		return pbJoin(
			pbStr(1, "const"),
			pbBytes(3, pbJoin(pbStr(1, name), pbBytes(2, buildTensorType(dims...)))),
			pbBytes(5, buildStrAttr("name", name)),
			pbBytes(5, pbJoin(pbStr(1, "val"), pbBytes(2, blobVal))),
		)
	}
	buildImmConstOp := func(name string, dims []uint64, vals ...float32) []byte {
		immVal := pbBytes(3, pbBytes(1, pbBytes(1, pbBytes(1, pbFloat32s(vals...)))))
		return pbJoin(
			pbStr(1, "const"),
			pbBytes(3, pbJoin(pbStr(1, name), pbBytes(2, buildTensorType(dims...)))),
			pbBytes(5, buildStrAttr("name", name)),
			pbBytes(5, pbJoin(pbStr(1, "val"), pbBytes(2, immVal))),
		)
	}
	buildOp := func(kind, name string, dims []uint64, args map[string]string) []byte {
		parts := [][]byte{
			pbStr(1, kind),
			pbBytes(3, pbJoin(pbStr(1, name), pbBytes(2, buildTensorType(dims...)))),
			pbBytes(5, buildStrAttr("name", name)),
		}
		var keys []string
		for k := range args {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			parts = append(parts, pbBytes(2, buildNamedArg(k, args[k])))
		}
		return pbJoin(parts...)
	}

	blk := pbJoin(
		pbStr(2, "y"),
		pbBytes(3, buildBlobConstOp("w", []uint64{2, 2}, "@model_path/weights/weight.bin", 64)),
		pbBytes(3, buildImmConstOp("b", []uint64{2}, 0.0, 1.5)),
		pbBytes(3, buildOp("linear", "lin0", []uint64{1, 2}, map[string]string{"x": "x", "weight": "w", "bias": "b"})),
		pbBytes(3, buildOp("relu", "y", []uint64{1, 2}, map[string]string{"x": "lin0"})),
	)
	fn := pbJoin(
		pbBytes(1, pbJoin(pbStr(1, "x"), pbBytes(2, buildTensorType(1, 2)))),
		pbStr(2, "CoreML6"),
		pbBytes(3, pbJoin(pbStr(1, "CoreML6"), pbBytes(2, blk))),
	)
	prog := pbJoin(pbUint(1, 1), pbBytes(2, pbJoin(pbStr(1, "main"), pbBytes(2, fn))))
	desc := pbJoin(
		pbBytes(1, pbFeature("x", []uint64{1, 2}, float32ArrType)),
		pbBytes(10, pbFeature("y", []uint64{1, 2}, float32ArrType)),
	)
	modelBytes := pbJoin(pbUint(1, 7), pbBytes(2, desc), pbBytes(502, prog))

	for _, xver := range []string{"26", "27"} {
		t.Run("Xcode"+xver, func(t *testing.T) {
			tmp := t.TempDir()
			pkgDir := filepath.Join(tmp, "Prog.mlpackage")
			if err := os.MkdirAll(filepath.Join(pkgDir, "Data", "com.apple.CoreML", "weights"), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(pkgDir, "Data", "com.apple.CoreML", "model.mlmodel"), modelBytes, 0o644); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(pkgDir, "Data", "com.apple.CoreML", "weights", "weight.bin"), []byte("weights-payload"), 0o644); err != nil {
				t.Fatal(err)
			}
			goOut := filepath.Join(tmp, "go")
			pyOut := filepath.Join(tmp, "py")
			if err := Compile(CompileOptions{InputPath: pkgDir, OutputDir: goOut, XcodeVer: xver}); err != nil {
				t.Fatalf("Compile package failed: %v", err)
			}
			runPythonCoreML(t, pkgDir, pyOut, xver)
			assertDirsByteIdentical(t, filepath.Join(pyOut, "Prog.mlmodelc"), filepath.Join(goOut, "Prog.mlmodelc"))
		})
	}
}

func TestMalformedAndUnsupportedInputsFailCleanly(t *testing.T) {
	cases := []struct {
		name string
		data []byte
		want string
	}{
		{name: "TruncatedVarint", data: []byte{0x80}, want: "truncated protobuf varint"},
		{name: "VarintOverflow", data: []byte{0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x02}, want: "overflows uint64"},
		{name: "BadWireType3", data: []byte{0x0b}, want: "unsupported protobuf wire type 3"},
		{name: "BadWireType4", data: []byte{0x0c}, want: "unsupported protobuf wire type 4"},
		{name: "TruncatedLengthDelimited", data: []byte{0x12, 0x10, 0x01}, want: "truncated protobuf length-delimited"},
		{name: "TruncatedFixed32", data: []byte{0x0d, 0x01, 0x02}, want: "truncated protobuf fixed32"},
		{name: "TruncatedFixed64", data: []byte{0x09, 0x01, 0x02, 0x03}, want: "truncated protobuf fixed64"},
		{name: "InvalidFieldZero", data: []byte{0x00, 0x01}, want: "field number 0"},
		{name: "UnsupportedSpecVersion", data: pbUint(1, 5), want: "specification version 1"},
		{name: "UnsupportedModelField", data: pbJoin(pbUint(1, 1), pbUint(99, 1)), want: "not covered"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := CompileNetwork(tc.data, "Bad")
			if err == nil {
				t.Fatalf("expected error containing %q, got nil", tc.want)
			}
			if !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("expected error containing %q, got %q", tc.want, err.Error())
			}
		})
	}

	// Non-finite float32 constant must be rejected.
	if _, err := hexFloatPython(float32(math.NaN())); err == nil {
		t.Fatal("expected error for NaN float32")
	}
	if _, err := hexFloatPython(float32(math.Inf(1))); err == nil {
		t.Fatal("expected error for +Inf float32")
	}

	// Missing input file & invalid Xcode version.
	if err := Compile(CompileOptions{InputPath: filepath.Join(t.TempDir(), "missing.mlmodel"), OutputDir: t.TempDir()}); err == nil {
		t.Fatal("expected error for missing input file")
	}
	if err := Compile(CompileOptions{InputPath: "x.mlmodel", OutputDir: t.TempDir(), XcodeVer: "99"}); err == nil {
		t.Fatal("expected error for invalid Xcode version")
	}
}

func TestRejectedUnsupportedFeatureAndBiasFields(t *testing.T) {
	makeFeature := func(name string, shape []uint64, extraFD []byte, extraFT []byte) []byte {
		var packedShape []byte
		for _, d := range shape {
			packedShape = append(packedShape, pbVarint(d)...)
		}
		ma := pbJoin(pbBytes(1, packedShape), pbUint(2, doubleType))
		ft := pbJoin(pbBytes(5, ma), extraFT)
		return pbJoin(pbStr(1, name), pbBytes(3, ft), extraFD)
	}
	makeModel := func(inFD, outFD, ipLayer []byte) []byte {
		desc := pbJoin(pbBytes(1, inFD), pbBytes(10, outFD))
		nn := pbBytes(1, ipLayer)
		return pbJoin(pbUint(1, 1), pbBytes(2, desc), pbBytes(500, nn))
	}
	validIn := makeFeature("x", []uint64{2}, nil, nil)
	validOut := makeFeature("y", []uint64{1}, nil, nil)
	validIP := pbJoin(
		pbStr(1, "dense"),
		pbStr(2, "x"),
		pbStr(3, "y"),
		pbBytes(140, pbJoin(
			pbUint(1, 2),
			pbUint(2, 1),
			pbUint(10, 1),
			pbBytes(20, pbBytes(1, pbFloat32s(1.0, 2.0))),
			pbBytes(21, pbBytes(1, pbFloat32s(0.5))),
		)),
	)

	// 1. shortDescription (field 2) on FeatureDescription must be rejected.
	badShortDesc := makeFeature("x", []uint64{2}, pbStr(2, "input vector"), nil)
	if _, err := CompileNetwork(makeModel(badShortDesc, validOut, validIP), "BadSD"); err == nil || !strings.Contains(err.Error(), "not covered") {
		t.Fatalf("expected shortDescription rejection, got %v", err)
	}

	// 2. isOptional (field 1000) on FeatureType must be rejected.
	badOptional := makeFeature("x", []uint64{2}, nil, pbUint(1000, 1))
	if _, err := CompileNetwork(makeModel(badOptional, validOut, validIP), "BadOpt"); err == nil || !strings.Contains(err.Error(), "not covered") {
		t.Fatalf("expected isOptional rejection, got %v", err)
	}

	// 3. Unsupported bias field (float16Value field 2) must be rejected.
	badBiasIP := pbJoin(
		pbStr(1, "dense"),
		pbStr(2, "x"),
		pbStr(3, "y"),
		pbBytes(140, pbJoin(
			pbUint(1, 2),
			pbUint(2, 1),
			pbUint(10, 1),
			pbBytes(20, pbBytes(1, pbFloat32s(1.0, 2.0))),
			pbBytes(21, pbJoin(pbBytes(1, pbFloat32s(0.5)), pbBytes(2, []byte{0x00, 0x3c}))),
		)),
	)
	if _, err := CompileNetwork(makeModel(validIn, validOut, badBiasIP), "BadBias"); err == nil || !strings.Contains(err.Error(), "bias dense") {
		t.Fatalf("expected bias float16Value rejection, got %v", err)
	}

	// 4. Layer containing both innerProduct (140) and activation (130) must be rejected.
	bothLayer := pbJoin(validIP, pbBytes(130, pbBytes(10, nil)))
	if _, err := CompileNetwork(makeModel(validIn, validOut, bothLayer), "BadBoth"); err == nil || !strings.Contains(err.Error(), "both innerProduct and activation") {
		t.Fatalf("expected dual innerProduct+activation rejection, got %v", err)
	}

	// 5. Zero-dimension layer missing weights message (field 20) must be rejected.
	zeroIn := makeFeature("x", []uint64{0}, nil, nil)
	zeroIP := pbJoin(
		pbStr(1, "dense"),
		pbStr(2, "x"),
		pbStr(3, "y"),
		pbBytes(140, pbJoin(pbUint(1, 0), pbUint(2, 1))),
	)
	if _, err := CompileNetwork(makeModel(zeroIn, validOut, zeroIP), "ZeroNoW"); err == nil || !strings.Contains(err.Error(), "field 20") {
		t.Fatalf("expected missing weights field 20 rejection, got %v", err)
	}

	// 6. Subdirectory under weights/ in .mlpackage must be rejected.
	buildTensorType := func(dims ...uint64) []byte {
		var parts [][]byte
		parts = append(parts, pbUint(1, milFP32))
		for _, d := range dims {
			parts = append(parts, pbBytes(3, pbBytes(1, pbUint(1, d))))
		}
		return pbBytes(1, pbJoin(parts...))
	}
	buildStrAttr := func(key, val string) []byte {
		sVal := pbBytes(3, pbBytes(1, pbBytes(4, pbStr(1, val))))
		return pbJoin(pbStr(1, key), pbBytes(2, sVal))
	}
	buildNamedArg := func(key, name string) []byte {
		return pbJoin(pbStr(1, key), pbBytes(2, pbBytes(1, pbStr(1, name))))
	}
	buildOp := func(kind, name string, dims []uint64, args map[string]string) []byte {
		parts := [][]byte{
			pbStr(1, kind),
			pbBytes(3, pbJoin(pbStr(1, name), pbBytes(2, buildTensorType(dims...)))),
			pbBytes(5, buildStrAttr("name", name)),
		}
		var keys []string
		for k := range args {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			parts = append(parts, pbBytes(2, buildNamedArg(k, args[k])))
		}
		return pbJoin(parts...)
	}
	blk := pbJoin(
		pbStr(2, "y"),
		pbBytes(3, buildOp("linear", "lin0", []uint64{1, 2}, map[string]string{"x": "x"})),
		pbBytes(3, buildOp("relu", "y", []uint64{1, 2}, map[string]string{"x": "lin0"})),
	)
	fn := pbJoin(
		pbBytes(1, pbJoin(pbStr(1, "x"), pbBytes(2, buildTensorType(1, 2)))),
		pbStr(2, "CoreML6"),
		pbBytes(3, pbJoin(pbStr(1, "CoreML6"), pbBytes(2, blk))),
	)
	prog := pbJoin(pbUint(1, 1), pbBytes(2, pbJoin(pbStr(1, "main"), pbBytes(2, fn))))
	pdesc := pbJoin(
		pbBytes(1, pbFeature("x", []uint64{1, 2}, float32ArrType)),
		pbBytes(10, pbFeature("y", []uint64{1, 2}, float32ArrType)),
	)
	pkgBytes := pbJoin(pbUint(1, 7), pbBytes(2, pdesc), pbBytes(502, prog))
	pkgDir := filepath.Join(t.TempDir(), "SubDir.mlpackage")
	if err := os.MkdirAll(filepath.Join(pkgDir, "Data", "com.apple.CoreML", "weights", "nested"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(pkgDir, "Data", "com.apple.CoreML", "model.mlmodel"), pkgBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := CompilePackage(pkgDir, "SubDir", "27"); err == nil || !strings.Contains(err.Error(), "unsupported subdirectory") {
		t.Fatalf("expected weights subdirectory rejection, got %v", err)
	}
}
