// Package coremltool provides a native Go implementation of the iNIX Core ML
// compiler (`coremlc compile`) covering:
//   - Neural networks (spec version 1): innerProduct layers (with or without
//     bias) optionally followed by a fused ReLU activation, over 1-D double
//     multi-array input/output features.
//   - ML Program packages (spec version 7): `linear` and `relu` over float32
//     tensors with weights files copied verbatim.
//
// All unsupported protobuf wire types, truncated fields, invalid UTF-8 strings,
// non-finite floats, and uncovered model structures return explicit errors.
package coremltool

import (
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

const (
	doubleType       = 0x10040
	float32ArrType   = 0x10020
	milFP32          = 11
	nnPreHex         = "f4010000010000000000000002000000000000000100000000000000070000000000000067656e657269630100000000000000000000000000000000000000000000000000000000000000"
	mlPreHex         = "f6010000050000000000000000000000000000000000000000000000070000000000000067656e657269630700000000000000000000000000000000000000000000000000000000000000"
	buildInfoXcode26 = `[buildInfo = dict<tensor<string, []>, tensor<string, []>>({{"coremlc-component-MIL", "3500.14.1"}, {"coremlc-version", "3500.32.1"}})]`
	buildInfoXcode27 = `[buildInfo = dict<tensor<string, []>, tensor<string, []>>({{"coremlc-component-MIL", "3600.16.1"}, {"coremlc-version", "3600.25.1"}})]`
)

var (
	nnPre, _ = hex.DecodeString(nnPreHex)
	mlPre, _ = hex.DecodeString(mlPreHex)
)

// CompileOptions configures a Core ML compilation.
type CompileOptions struct {
	InputPath string // .mlmodel file or .mlpackage directory
	OutputDir string // parent directory; output is written to <OutputDir>/<Name>.mlmodelc
	XcodeVer  string // optional override: "", "26", or "27" (falls back to INIX_COREML_XCODE)
}

// Compile compiles InputPath into <OutputDir>/<Name>.mlmodelc.
func Compile(opts CompileOptions) error {
	if opts.InputPath == "" {
		return errors.New("coremlc: input path is required")
	}
	if opts.OutputDir == "" {
		return errors.New("coremlc: output directory is required")
	}
	xcodeVer := opts.XcodeVer
	if xcodeVer == "" {
		xcodeVer = os.Getenv("INIX_COREML_XCODE")
	}
	if xcodeVer != "" && xcodeVer != "26" && xcodeVer != "27" {
		return fmt.Errorf("coremlc: INIX_COREML_XCODE must be 26 or 27, got %q", xcodeVer)
	}

	src := strings.TrimRight(opts.InputPath, string(filepath.Separator))
	if src == "" {
		src = opts.InputPath
	}
	base := filepath.Base(src)
	ext := filepath.Ext(base)
	name := strings.TrimSuffix(base, ext)
	if name == "" {
		return fmt.Errorf("coremlc: cannot derive model name from %q", opts.InputPath)
	}

	var (
		files map[string][]byte
		err   error
	)
	if strings.HasSuffix(src, ".mlpackage") {
		files, err = CompilePackage(src, name, xcodeVer)
	} else {
		data, readErr := os.ReadFile(src)
		if readErr != nil {
			return fmt.Errorf("coremlc: read %s: %w", src, readErr)
		}
		files, err = CompileNetwork(data, name)
	}
	if err != nil {
		return err
	}

	root := filepath.Join(opts.OutputDir, name+".mlmodelc")
	for rel, content := range files {
		dest := filepath.Join(root, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(dest), 0o755); err != nil {
			return fmt.Errorf("coremlc: mkdir %s: %w", filepath.Dir(dest), err)
		}
		if err := os.WriteFile(dest, content, 0o644); err != nil {
			return fmt.Errorf("coremlc: write %s: %w", dest, err)
		}
	}
	return nil
}

// ---- protobuf wire decoder ----

type pbField struct {
	num  uint64
	wire uint8
	uv   uint64 // wire == 0
	raw  []byte // wire == 1, 2, 5
}

func readVarint(b []byte, i int) (uint64, int, error) {
	var r uint64
	var s uint
	for {
		if i >= len(b) {
			return 0, 0, errors.New("coremlc: truncated protobuf varint")
		}
		c := b[i]
		i++
		if s == 63 && c > 1 {
			return 0, 0, errors.New("coremlc: protobuf varint overflows uint64")
		}
		r |= uint64(c&0x7F) << s
		if c&0x80 == 0 {
			return r, i, nil
		}
		s += 7
		if s >= 64 {
			return 0, 0, errors.New("coremlc: protobuf varint overflows uint64")
		}
	}
}

func parseFields(b []byte) ([]pbField, error) {
	var out []pbField
	i := 0
	for i < len(b) {
		k, next, err := readVarint(b, i)
		if err != nil {
			return nil, err
		}
		i = next
		fnum := k >> 3
		if fnum == 0 {
			return nil, errors.New("coremlc: invalid protobuf field number 0")
		}
		w := uint8(k & 7)
		switch w {
		case 0:
			v, next, err := readVarint(b, i)
			if err != nil {
				return nil, err
			}
			i = next
			out = append(out, pbField{num: fnum, wire: w, uv: v})
		case 1:
			if i+8 > len(b) {
				return nil, errors.New("coremlc: truncated protobuf fixed64 field")
			}
			out = append(out, pbField{num: fnum, wire: w, raw: b[i : i+8]})
			i += 8
		case 2:
			n, next, err := readVarint(b, i)
			if err != nil {
				return nil, err
			}
			i = next
			if n > uint64(len(b)-i) {
				return nil, fmt.Errorf("coremlc: truncated protobuf length-delimited field %d (need %d bytes, have %d)", fnum, n, len(b)-i)
			}
			out = append(out, pbField{num: fnum, wire: w, raw: b[i : i+int(n)]})
			i += int(n)
		case 5:
			if i+4 > len(b) {
				return nil, errors.New("coremlc: truncated protobuf fixed32 field")
			}
			out = append(out, pbField{num: fnum, wire: w, raw: b[i : i+4]})
			i += 4
		default:
			return nil, fmt.Errorf("coremlc: unsupported protobuf wire type %d", w)
		}
	}
	return out, nil
}

func oneField(fs []pbField, num uint64) (pbField, error) {
	var found pbField
	count := 0
	for _, f := range fs {
		if f.num == num {
			found = f
			count++
		}
	}
	if count != 1 {
		return pbField{}, fmt.Errorf("coremlc: field %d occurs %d times", num, count)
	}
	return found, nil
}

func oneUint(fs []pbField, num uint64) (uint64, error) {
	f, err := oneField(fs, num)
	if err != nil {
		return 0, err
	}
	if f.wire != 0 {
		return 0, fmt.Errorf("coremlc: field %d expected varint wire type 0, got %d", num, f.wire)
	}
	return f.uv, nil
}

func oneBytes(fs []pbField, num uint64) ([]byte, error) {
	f, err := oneField(fs, num)
	if err != nil {
		return nil, err
	}
	if f.wire != 2 {
		return nil, fmt.Errorf("coremlc: field %d expected length-delimited wire type 2, got %d", num, f.wire)
	}
	return f.raw, nil
}

func oneString(fs []pbField, num uint64) (string, error) {
	raw, err := oneBytes(fs, num)
	if err != nil {
		return "", err
	}
	if !utf8.Valid(raw) {
		return "", fmt.Errorf("coremlc: field %d contains invalid UTF-8", num)
	}
	return string(raw), nil
}

func manyBytes(fs []pbField, num uint64) ([][]byte, error) {
	var out [][]byte
	for _, f := range fs {
		if f.num == num {
			if f.wire != 2 {
				return nil, fmt.Errorf("coremlc: field %d expected length-delimited wire type 2, got %d", num, f.wire)
			}
			out = append(out, f.raw)
		}
	}
	return out, nil
}

func manyStrings(fs []pbField, num uint64) ([]string, error) {
	raws, err := manyBytes(fs, num)
	if err != nil {
		return nil, err
	}
	out := make([]string, 0, len(raws))
	for _, r := range raws {
		if !utf8.Valid(r) {
			return nil, fmt.Errorf("coremlc: field %d contains invalid UTF-8", num)
		}
		out = append(out, string(r))
	}
	return out, nil
}

func onlyFields(fs []pbField, what string, allowed ...uint64) error {
	set := make(map[uint64]struct{}, len(allowed))
	for _, a := range allowed {
		set[a] = struct{}{}
	}
	extraMap := make(map[uint64]struct{})
	for _, f := range fs {
		if _, ok := set[f.num]; !ok {
			extraMap[f.num] = struct{}{}
		}
	}
	if len(extraMap) == 0 {
		return nil
	}
	extra := make([]uint64, 0, len(extraMap))
	for k := range extraMap {
		extra = append(extra, k)
	}
	sort.Slice(extra, func(i, j int) bool { return extra[i] < extra[j] })
	return fmt.Errorf("coremlc: %s: fields %v are not covered", what, extra)
}

func parsePackedVarints(b []byte) ([]uint64, error) {
	var out []uint64
	i := 0
	for i < len(b) {
		v, next, err := readVarint(b, i)
		if err != nil {
			return nil, err
		}
		i = next
		out = append(out, v)
	}
	return out, nil
}

// ---- ordered JSON encoder matching Apple's formatting ----

type kvItem struct {
	key string
	val any
}

type orderedDict struct {
	items []kvItem
}

func jsonString(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range s {
		switch r {
		case '\\':
			b.WriteString(`\\`)
		case '"':
			b.WriteString(`\"`)
		case '\b':
			b.WriteString(`\b`)
		case '\f':
			b.WriteString(`\f`)
		case '\n':
			b.WriteString(`\n`)
		case '\r':
			b.WriteString(`\r`)
		case '\t':
			b.WriteString(`\t`)
		default:
			if r < 0x20 {
				fmt.Fprintf(&b, `\u%04x`, r)
			} else {
				b.WriteRune(r)
			}
		}
	}
	b.WriteByte('"')
	return b.String()
}

func formatAppleJSON(v any, ind int) (string, error) {
	p := strings.Repeat("  ", ind)
	q := strings.Repeat("  ", ind+1)
	switch val := v.(type) {
	case orderedDict:
		if len(val.items) == 0 {
			return "{\n\n" + p + "}", nil
		}
		parts := make([]string, 0, len(val.items))
		for _, it := range val.items {
			rendered, err := formatAppleJSON(it.val, ind+1)
			if err != nil {
				return "", err
			}
			parts = append(parts, q+jsonString(it.key)+" : "+rendered)
		}
		return "{\n" + strings.Join(parts, ",\n") + "\n" + p + "}", nil
	case []any:
		if len(val) == 0 {
			return "[\n\n" + p + "]", nil
		}
		parts := make([]string, 0, len(val))
		for _, el := range val {
			rendered, err := formatAppleJSON(el, ind+1)
			if err != nil {
				return "", err
			}
			parts = append(parts, q+rendered)
		}
		return "[\n" + strings.Join(parts, ",\n") + "\n" + p + "]", nil
	case string:
		return jsonString(val), nil
	case nil:
		return "null", nil
	case bool:
		if val {
			return "true", nil
		}
		return "false", nil
	case int:
		return strconv.Itoa(val), nil
	case uint64:
		return strconv.FormatUint(val, 10), nil
	case float64:
		if math.IsNaN(val) || math.IsInf(val, 0) {
			return "", fmt.Errorf("coremlc: non-finite float in JSON output: %v", val)
		}
		return strconv.FormatFloat(val, 'g', -1, 64), nil
	default:
		return "", fmt.Errorf("coremlc: unsupported JSON value type %T", v)
	}
}

type layerOrderKey struct {
	bias  bool
	isOut bool
}

var layerOrder = map[layerOrderKey][]string{
	{true, true}:   strings.Fields("has_prelu top has_biases weights nC blob_weights type has_relu attributes bottom debug_info has_tanh blob_biases name nB"),
	{false, true}:  strings.Fields("has_prelu top has_biases weights nC blob_weights type has_relu attributes bottom debug_info has_tanh name nB"),
	{true, false}:  strings.Fields("nB top has_biases weights nC blob_weights type has_relu bottom blob_biases has_tanh debug_info name has_prelu"),
	{false, false}: strings.Fields("nB top has_biases weights nC blob_weights type has_relu bottom debug_info has_tanh name has_prelu"),
}

func makeOrdered(m map[string]any, order []string) (orderedDict, error) {
	if len(m) != len(order) {
		return orderedDict{}, errors.New("coremlc: dictionary key set differs from oracle")
	}
	items := make([]kvItem, 0, len(order))
	for _, k := range order {
		v, ok := m[k]
		if !ok {
			return orderedDict{}, fmt.Errorf("coremlc: missing expected dictionary key %q", k)
		}
		items = append(items, kvItem{key: k, val: v})
	}
	return orderedDict{items: items}, nil
}

// ---- binary helpers ----

func sha256Base64(b []byte) string {
	sum := sha256.Sum256(b)
	return base64.StdEncoding.EncodeToString(sum[:])
}

func appendU64LE(out *[]byte, v uint64) {
	var buf [8]byte
	binary.LittleEndian.PutUint64(buf[:], v)
	*out = append(*out, buf[:]...)
}

type byteKV struct {
	k []byte
	v []byte
}

func encodeSection(name string, pairs []byteKV) []byte {
	var out []byte
	appendU64LE(&out, uint64(len(name)))
	out = append(out, name...)
	appendU64LE(&out, uint64(len(pairs)))
	for _, p := range pairs {
		appendU64LE(&out, uint64(len(p.k)))
		out = append(out, p.k...)
		appendU64LE(&out, uint64(len(p.v)))
		out = append(out, p.v...)
	}
	return out
}

func encodeAnalytics(details []byteKV, modelName string, modelBytes []byte) []byte {
	out := encodeSection("NeuralNetworkModelDetails", details)
	spec := encodeSection("SpecificationDetails", []byteKV{
		{k: []byte("modelHash"), v: []byte(sha256Base64(modelBytes))},
		{k: []byte("modelName"), v: []byte(modelName)},
	})
	return append(out, spec...)
}

func encodeCoreMLData(pre []byte, desc []byte, tail []byte) []byte {
	d := make([]byte, 0, len(desc)+3)
	d = append(d, desc...)
	d = append(d, 0xa2, 0x06, 0x00)
	out := make([]byte, 0, len(pre)+8+len(d)+len(tail))
	out = append(out, pre...)
	appendU64LE(&out, uint64(len(d)))
	out = append(out, d...)
	out = append(out, tail...)
	return out
}

func availabilityDict(ios, mac, tv, watch string) orderedDict {
	return orderedDict{items: []kvItem{
		{key: "macOS", val: mac},
		{key: "tvOS", val: tv},
		{key: "visionOS", val: "1.0"},
		{key: "watchOS", val: watch},
		{key: "iOS", val: ios},
		{key: "macCatalyst", val: ios},
	}}
}

// ---- common feature description ----

type featureDesc struct {
	name  string
	shape []uint64
	dtype uint64
}

func parseFeature(raw []byte) (featureDesc, error) {
	fd, err := parseFields(raw)
	if err != nil {
		return featureDesc{}, err
	}
	name, err := oneString(fd, 1)
	if err != nil {
		return featureDesc{}, err
	}
	if err := onlyFields(fd, "feature "+name, 1, 3); err != nil {
		return featureDesc{}, err
	}
	ftRaw, err := oneBytes(fd, 3)
	if err != nil {
		return featureDesc{}, err
	}
	ftFields, err := parseFields(ftRaw)
	if err != nil {
		return featureDesc{}, err
	}
	if err := onlyFields(ftFields, "feature type "+name, 5); err != nil {
		return featureDesc{}, err
	}
	maRaw, err := oneBytes(ftFields, 5)
	if err != nil {
		return featureDesc{}, err
	}
	ma, err := parseFields(maRaw)
	if err != nil {
		return featureDesc{}, err
	}
	shapeRaw, err := oneBytes(ma, 1)
	if err != nil {
		return featureDesc{}, err
	}
	shape, err := parsePackedVarints(shapeRaw)
	if err != nil {
		return featureDesc{}, err
	}
	dtype, err := oneUint(ma, 2)
	if err != nil {
		return featureDesc{}, err
	}
	if err := onlyFields(ma, "feature "+name, 1, 2); err != nil {
		return featureDesc{}, err
	}
	return featureDesc{name: name, shape: shape, dtype: dtype}, nil
}

func readDescription(top []pbField) ([]byte, featureDesc, featureDesc, error) {
	desc, err := oneBytes(top, 2)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, err
	}
	d, err := parseFields(desc)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, err
	}
	for _, f := range d {
		if f.num != 1 && f.num != 10 {
			return nil, featureDesc{}, featureDesc{}, errors.New("coremlc: description beyond one input and one output")
		}
	}
	inRaw, err := oneBytes(d, 1)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, err
	}
	outRaw, err := oneBytes(d, 10)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, err
	}
	inFeat, err := parseFeature(inRaw)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, err
	}
	outFeat, err := parseFeature(outRaw)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, err
	}
	return desc, inFeat, outFeat, nil
}

// ---- neural network (specification version 1) ----

type ipLayer struct {
	name   string
	nIn    uint64
	nOut   uint64
	bias   bool
	w      []byte
	b      []byte
	top    string
	bottom string
	relu   bool
}

func align64(n uint64) uint64 {
	if n%64 == 0 {
		return n
	}
	return n + (64 - n%64)
}

func buildWeights(ips []ipLayer) ([]byte, map[string]int) {
	type planItem struct {
		kind  string
		index int
	}
	var plan []planItem
	for i, l := range ips {
		plan = append(plan, planItem{kind: "hdr", index: i})
		if l.bias {
			plan = append(plan, planItem{kind: "bias", index: i}, planItem{kind: "pad", index: i})
		}
		plan = append(plan, planItem{kind: "w", index: i})
	}
	tableLen := uint64(8 + 16*len(plan))
	start := align64(tableLen)
	pos := start
	var body []byte
	sizes := make([]uint64, 0, len(plan))
	ids := make(map[string]int, len(plan))

	for idx, p := range plan {
		l := ips[p.index]
		ids[fmt.Sprintf("%s:%d", p.kind, p.index)] = idx
		switch p.kind {
		case "hdr":
			if p.index == 0 {
				sizes = append(sizes, start-tableLen)
			} else {
				sizes = append(sizes, align64(pos)-pos)
			}
		case "pad":
			gap := align64(pos) - pos
			sizes = append(sizes, gap)
			pos += gap
		case "bias":
			pos = align64(pos)
			need := int(pos - start)
			if len(body) < need {
				body = append(body, make([]byte, need-len(body))...)
			}
			targetLen := int(16 * l.nOut)
			blob := make([]byte, targetLen)
			copy(blob, l.b)
			body = append(body, blob...)
			pos += uint64(len(blob))
			sizes = append(sizes, uint64(len(blob)))
		case "w":
			pos = align64(pos)
			need := int(pos - start)
			if len(body) < need {
				body = append(body, make([]byte, need-len(body))...)
			}
			body = append(body, l.w...)
			pos += uint64(len(l.w))
			sizes = append(sizes, uint64(len(l.w)))
		}
	}

	out := make([]byte, 0, int(start)+len(body))
	appendU64LE(&out, uint64(len(plan)))
	for n, sz := range sizes {
		appendU64LE(&out, uint64(n))
		appendU64LE(&out, sz)
	}
	if uint64(len(out)) < start {
		out = append(out, make([]byte, start-uint64(len(out)))...)
	}
	out = append(out, body...)
	return out, ids
}

func shapeDictOrder(names map[string]struct{}) ([]string, error) {
	if len(names) == 2 {
		_, hx := names["x"]
		_, hy := names["y"]
		if hx && hy {
			return []string{"y", "x"}, nil
		}
	}
	if len(names) == 3 {
		_, hx := names["x"]
		_, hr0 := names["r0"]
		_, hy := names["y"]
		if hx && hr0 && hy {
			return []string{"x", "r0", "y"}, nil
		}
	}
	sorted := make([]string, 0, len(names))
	for k := range names {
		sorted = append(sorted, k)
	}
	sort.Strings(sorted)
	return nil, fmt.Errorf("coremlc: blob names %v: layer_shapes dictionary order is only known for x/y and x/r0/y", sorted)
}

func readNetwork(data []byte) ([]byte, featureDesc, featureDesc, []ipLayer, int, error) {
	top, err := parseFields(data)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}
	if err := onlyFields(top, "model", 1, 2, 500); err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}
	specVer, err := oneUint(top, 1)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}
	if specVer != 1 {
		return nil, featureDesc{}, featureDesc{}, nil, 0, errors.New("coremlc: only specification version 1 is covered for a neural network")
	}
	desc, inFeat, outFeat, err := readDescription(top)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}
	if len(inFeat.shape) != 1 || len(outFeat.shape) != 1 || inFeat.dtype != doubleType || outFeat.dtype != doubleType {
		return nil, featureDesc{}, featureDesc{}, nil, 0, errors.New("coremlc: only 1-D double multi-array features are covered")
	}
	nnRaw, err := oneBytes(top, 500)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}
	nn, err := parseFields(nnRaw)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}
	if err := onlyFields(nn, "neuralNetwork", 1); err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}
	layerRaws, err := manyBytes(nn, 1)
	if err != nil {
		return nil, featureDesc{}, featureDesc{}, nil, 0, err
	}

	var ips []ipLayer
	cur := inFeat.name
	for _, lraw := range layerRaws {
		lf, err := parseFields(lraw)
		if err != nil {
			return nil, featureDesc{}, featureDesc{}, nil, 0, err
		}
		name, err := oneString(lf, 1)
		if err != nil {
			return nil, featureDesc{}, featureDesc{}, nil, 0, err
		}
		if err := onlyFields(lf, "layer "+name, 1, 2, 3, 130, 140); err != nil {
			return nil, featureDesc{}, featureDesc{}, nil, 0, err
		}
		ins, err := manyStrings(lf, 2)
		if err != nil {
			return nil, featureDesc{}, featureDesc{}, nil, 0, err
		}
		outs, err := manyStrings(lf, 3)
		if err != nil {
			return nil, featureDesc{}, featureDesc{}, nil, 0, err
		}
		if len(ins) != 1 || ins[0] != cur || len(outs) != 1 {
			return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: only a single chain from the input is covered", name)
		}
		hasIP := false
		hasAct := false
		for _, f := range lf {
			if f.num == 140 {
				hasIP = true
			} else if f.num == 130 {
				hasAct = true
			}
		}
		if hasIP && hasAct {
			return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: cannot contain both innerProduct and activation", name)
		}
		if hasIP {
			ipRaw, err := oneBytes(lf, 140)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			ip, err := parseFields(ipRaw)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			if err := onlyFields(ip, "layer "+name, 1, 2, 10, 20, 21); err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			nIn, err := oneUint(ip, 1)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			nOut, err := oneUint(ip, 2)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			hasBias := false
			for _, f := range ip {
				if f.num == 10 {
					if f.wire != 0 {
						return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: field 10 expected varint", name)
					}
					hasBias = f.uv != 0
				}
			}
			var w []byte
			if nIn > 0 && nOut > 0 && (nIn > math.MaxUint64/4 || nIn*4 > math.MaxUint64/nOut) {
				return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: weight dimensions overflow", name)
			}
			wMsgRaw, err := oneBytes(ip, 20)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			wMsg, err := parseFields(wMsgRaw)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			if len(wMsg) != 1 {
				return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: weights must be a float32 list", name)
			}
			w, err = oneBytes(wMsg, 1)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			if uint64(len(w)) != 4*nIn*nOut {
				return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: weights size %d != %d", name, len(w), 4*nIn*nOut)
			}
			var b []byte
			if hasBias {
				if nOut > math.MaxUint64/16 {
					return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: bias dimensions overflow", name)
				}
				bMsgRaw, err := oneBytes(ip, 21)
				if err != nil {
					return nil, featureDesc{}, featureDesc{}, nil, 0, err
				}
				bMsg, err := parseFields(bMsgRaw)
				if err != nil {
					return nil, featureDesc{}, featureDesc{}, nil, 0, err
				}
				if err := onlyFields(bMsg, "bias "+name, 1); err != nil {
					return nil, featureDesc{}, featureDesc{}, nil, 0, err
				}
				b, err = oneBytes(bMsg, 1)
				if err != nil {
					return nil, featureDesc{}, featureDesc{}, nil, 0, err
				}
				if uint64(len(b)) != 4*nOut {
					return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: bias size %d != %d", name, len(b), 4*nOut)
				}
			}
			ips = append(ips, ipLayer{
				name:   name,
				nIn:    nIn,
				nOut:   nOut,
				bias:   hasBias,
				w:      w,
				b:      b,
				top:    outs[0],
				bottom: cur,
				relu:   false,
			})
		} else {
			actRaw, err := oneBytes(lf, 130)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			act, err := parseFields(actRaw)
			if err != nil {
				return nil, featureDesc{}, featureDesc{}, nil, 0, err
			}
			if len(act) != 1 || act[0].num != 10 || act[0].wire != 2 || len(act[0].raw) != 0 {
				return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: only a ReLU right after an innerProduct is covered", name)
			}
			if len(ips) == 0 || ips[len(ips)-1].relu || ips[len(ips)-1].top != cur {
				return nil, featureDesc{}, featureDesc{}, nil, 0, fmt.Errorf("coremlc: layer %s: only a ReLU right after an innerProduct is covered", name)
			}
			ips[len(ips)-1].relu = true
			ips[len(ips)-1].top = outs[0]
		}
		cur = outs[0]
	}
	if len(ips) == 0 || cur != outFeat.name {
		return nil, featureDesc{}, featureDesc{}, nil, 0, errors.New("coremlc: layer wiring differs from the model description")
	}
	for i := 0; i+1 < len(ips); i++ {
		if ips[i].nOut != ips[i+1].nIn {
			return nil, featureDesc{}, featureDesc{}, nil, 0, errors.New("coremlc: layer sizes do not chain")
		}
	}
	if ips[0].nIn != inFeat.shape[0] || ips[len(ips)-1].nOut != outFeat.shape[0] {
		return nil, featureDesc{}, featureDesc{}, nil, 0, errors.New("coremlc: layer sizes differ from the model description")
	}
	if ips[len(ips)-1].relu {
		return nil, featureDesc{}, featureDesc{}, nil, 0, errors.New("coremlc: a ReLU on the output layer is not in the oracle")
	}
	return desc, inFeat, outFeat, ips, len(layerRaws), nil
}

// CompileNetwork compiles a Core ML neural network (.mlmodel bytes) into its
// .mlmodelc file map.
func CompileNetwork(data []byte, name string) (map[string][]byte, error) {
	desc, inFeat, outFeat, ips, nlayers, err := readNetwork(data)
	if err != nil {
		return nil, err
	}
	weights, ids := buildWeights(ips)
	layers := make([]any, 0, len(ips))
	reluCount := 0
	for i, l := range ips {
		isOut := i == len(ips)-1
		hasBiasInt := 0
		if l.bias {
			hasBiasInt = 1
		}
		hasReluInt := 0
		if l.relu {
			hasReluInt = 1
			reluCount++
		}
		d := map[string]any{
			"has_prelu":    0,
			"top":          l.top,
			"has_biases":   hasBiasInt,
			"weights":      orderedDict{},
			"nC":           l.nOut,
			"blob_weights": ids[fmt.Sprintf("w:%d", i)],
			"type":         "inner_product",
			"has_relu":     hasReluInt,
			"bottom":       l.bottom,
			"debug_info":   l.name,
			"has_tanh":     0,
			"name":         l.name,
			"nB":           l.nIn,
		}
		if l.bias {
			d["blob_biases"] = ids[fmt.Sprintf("bias:%d", i)]
		}
		if isOut {
			d["attributes"] = orderedDict{items: []kvItem{{key: "is_output", val: 1}}}
		}
		order, ok := layerOrder[layerOrderKey{bias: l.bias, isOut: isOut}]
		if !ok {
			return nil, errors.New("coremlc: this layer key set (no bias, not the output) is not in the oracle")
		}
		ord, err := makeOrdered(d, order)
		if err != nil {
			return nil, err
		}
		layers = append(layers, ord)
	}

	netObj := orderedDict{items: []kvItem{
		{key: "storage", val: "model.espresso.weights"},
		{key: "analyses", val: orderedDict{}},
		{key: "properties", val: orderedDict{}},
		{key: "format_version", val: 200},
		{key: "metadata_in_weights", val: []any{}},
		{key: "layers", val: layers},
	}}
	netStr, err := formatAppleJSON(netObj, 0)
	if err != nil {
		return nil, err
	}
	netBytes := []byte(netStr)

	namesSet := map[string]struct{}{inFeat.name: {}, outFeat.name: {}}
	sizes := map[string]uint64{inFeat.name: inFeat.shape[0], outFeat.name: outFeat.shape[0]}
	for _, l := range ips {
		namesSet[l.top] = struct{}{}
		sizes[l.top] = l.nOut
	}
	sOrder, err := shapeDictOrder(namesSet)
	if err != nil {
		return nil, err
	}
	shapeItems := make([]kvItem, 0, len(sOrder))
	for _, n := range sOrder {
		shapeItems = append(shapeItems, kvItem{
			key: n,
			val: orderedDict{items: []kvItem{
				{key: "k", val: sizes[n]},
				{key: "w", val: 1},
				{key: "n", val: 1},
				{key: "h", val: 1},
			}},
		})
	}
	shapeStr, err := formatAppleJSON(orderedDict{items: []kvItem{
		{key: "layer_shapes", val: orderedDict{items: shapeItems}},
	}}, 0)
	if err != nil {
		return nil, err
	}
	shapeBytes := []byte(shapeStr)

	makeSchema := func(n string, v uint64) orderedDict {
		return orderedDict{items: []kvItem{
			{key: "hasShapeFlexibility", val: "0"},
			{key: "isOptional", val: "0"},
			{key: "dataType", val: "Double"},
			{key: "formattedType", val: fmt.Sprintf("MultiArray (Double %d)", v)},
			{key: "shortDescription", val: ""},
			{key: "shape", val: fmt.Sprintf("[%d]", v)},
			{key: "name", val: n},
			{key: "type", val: "MultiArray"},
		}}
	}
	histItems := []kvItem{{key: "InnerProduct", val: len(ips)}}
	if reluCount > 0 {
		histItems = append(histItems, kvItem{key: "ActivationReLU", val: reluCount})
	}
	metaObj := []any{orderedDict{items: []kvItem{
		{key: "metadataOutputVersion", val: "3.0"},
		{key: "storagePrecision", val: "Float32"},
		{key: "outputSchema", val: []any{makeSchema(outFeat.name, outFeat.shape[0])}},
		{key: "modelParameters", val: []any{}},
		{key: "specificationVersion", val: 1},
		{key: "computePrecision", val: "Float16"},
		{key: "isUpdatable", val: "0"},
		{key: "stateSchema", val: []any{}},
		{key: "availability", val: availabilityDict("11.0", "10.13", "11.0", "4.0")},
		{key: "modelType", val: orderedDict{items: []kvItem{{key: "name", val: "MLModelType_neuralNetwork"}}}},
		{key: "userDefinedMetadata", val: orderedDict{}},
		{key: "inputSchema", val: []any{makeSchema(inFeat.name, inFeat.shape[0])}},
		{key: "generatedClassName", val: name},
		{key: "neuralNetworkLayerTypeHistogram", val: orderedDict{items: histItems}},
		{key: "method", val: "predict"},
	}}}
	metaStr, err := formatAppleJSON(metaObj, 0)
	if err != nil {
		return nil, err
	}
	metaBytes := []byte(metaStr)

	var tail []byte
	appendU64LE(&tail, 500)
	appendU64LE(&tail, 1)
	appendU64LE(&tail, uint64(len(outFeat.name)))
	tail = append(tail, outFeat.name...)
	cd := encodeCoreMLData(nnPre, desc, tail)

	an := encodeAnalytics([]byteKV{
		{k: []byte("containsCustomLayer"), v: []byte("0")},
		{k: []byte("modelDimension"), v: []byte(strconv.Itoa(nlayers))},
		{k: []byte("nnModelNetHash"), v: []byte(sha256Base64(netBytes))},
		{k: []byte("nnModelShapeHash"), v: []byte(sha256Base64(shapeBytes))},
		{k: []byte("nnModelWeightsHash"), v: []byte(sha256Base64(weights))},
	}, name, data)

	return map[string][]byte{
		"model.espresso.net":                      netBytes,
		"model.espresso.shape":                    shapeBytes,
		"model.espresso.weights":                  weights,
		"metadata.json":                           metaBytes,
		"coremldata.bin":                          cd,
		"analytics/coremldata.bin":                an,
		"model/coremldata.bin":                    make([]byte, 64),
		"neural_network_optionals/coremldata.bin": make([]byte, 40),
	}, nil
}

// ---- ML Program (specification version 7) ----

func hexFloatPython(v float32) (string, error) {
	f := float64(v)
	if math.IsNaN(f) || math.IsInf(f, 0) {
		return "", fmt.Errorf("coremlc: non-finite float32 constant: %v", v)
	}
	s := strconv.FormatFloat(f, 'x', -1, 64)
	idx := strings.IndexByte(s, 'p')
	if idx < 0 {
		return s, nil
	}
	mant, exp := s[:idx], s[idx+1:]
	if len(exp) >= 3 && (exp[0] == '+' || exp[0] == '-') && exp[1] == '0' {
		exp = exp[:1] + strings.TrimLeft(exp[1:], "0")
		if len(exp) == 1 {
			exp += "0"
		}
	}
	return mant + "p" + exp, nil
}

func milTensorType(vtRaw []byte) ([]uint64, error) {
	vt, err := parseFields(vtRaw)
	if err != nil {
		return nil, err
	}
	tRaw, err := oneBytes(vt, 1)
	if err != nil {
		return nil, err
	}
	t, err := parseFields(tRaw)
	if err != nil {
		return nil, err
	}
	if err := onlyFields(t, "tensor type", 1, 2, 3); err != nil {
		return nil, err
	}
	dt, err := oneUint(t, 1)
	if err != nil {
		return nil, err
	}
	if dt != milFP32 {
		return nil, errors.New("coremlc: only float32 tensors are covered")
	}
	dimRaws, err := manyBytes(t, 3)
	if err != nil {
		return nil, err
	}
	dims := make([]uint64, 0, len(dimRaws))
	for _, dr := range dimRaws {
		df, err := parseFields(dr)
		if err != nil {
			return nil, err
		}
		constRaw, err := oneBytes(df, 1)
		if err != nil {
			return nil, err
		}
		cf, err := parseFields(constRaw)
		if err != nil {
			return nil, err
		}
		dv, err := oneUint(cf, 1)
		if err != nil {
			return nil, err
		}
		dims = append(dims, dv)
	}
	return dims, nil
}

func formatTensorType(dims []uint64) string {
	parts := make([]string, len(dims))
	for i, d := range dims {
		parts[i] = strconv.FormatUint(d, 10)
	}
	return "tensor<fp32, [" + strings.Join(parts, ", ") + "]>"
}

func milStringVal(s string) string {
	return `tensor<string, []>("` + s + `")`
}

func parseMapEntries(raws [][]byte) (map[string][]byte, []string, error) {
	out := make(map[string][]byte, len(raws))
	order := make([]string, 0, len(raws))
	for _, r := range raws {
		ef, err := parseFields(r)
		if err != nil {
			return nil, nil, err
		}
		k, err := oneString(ef, 1)
		if err != nil {
			return nil, nil, err
		}
		v, err := oneBytes(ef, 2)
		if err != nil {
			return nil, nil, err
		}
		out[k] = v
		order = append(order, k)
	}
	return out, order, nil
}

func buildMILText(progRaw []byte, xcodeVer string) (string, string, []uint64, []string, []string, error) {
	buildInfo := buildInfoXcode26
	if xcodeVer == "27" {
		buildInfo = buildInfoXcode27
	}
	p, err := parseFields(progRaw)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	if err := onlyFields(p, "program", 1, 2); err != nil {
		return "", "", nil, nil, nil, err
	}
	funcRaws, err := manyBytes(p, 2)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	funcs, funcOrder, err := parseMapEntries(funcRaws)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	if len(funcOrder) != 1 || funcOrder[0] != "main" {
		return "", "", nil, nil, nil, errors.New("coremlc: only a single function `main` is covered")
	}
	f, err := parseFields(funcs["main"])
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	if err := onlyFields(f, "function", 1, 2, 3); err != nil {
		return "", "", nil, nil, nil, err
	}
	opset, err := oneString(f, 2)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	if opset != "CoreML6" {
		return "", "", nil, nil, nil, errors.New("coremlc: only opset CoreML6 (iOS 16) is covered")
	}
	inRaws, err := manyBytes(f, 1)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	if len(inRaws) != 1 {
		return "", "", nil, nil, nil, errors.New("coremlc: exactly one function input is covered")
	}
	inFields, err := parseFields(inRaws[0])
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	xn, err := oneString(inFields, 1)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	inVtRaw, err := oneBytes(inFields, 2)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	xd, err := milTensorType(inVtRaw)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	blkRaws, err := manyBytes(f, 3)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	blks, _, err := parseMapEntries(blkRaws)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	blkRaw, ok := blks["CoreML6"]
	if !ok {
		return "", "", nil, nil, nil, errors.New("coremlc: missing CoreML6 block")
	}
	blk, err := parseFields(blkRaw)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	if err := onlyFields(blk, "block", 2, 3); err != nil {
		return "", "", nil, nil, nil, err
	}
	outs, err := manyStrings(blk, 2)
	if err != nil {
		return "", "", nil, nil, nil, err
	}
	opRaws, err := manyBytes(blk, 3)
	if err != nil {
		return "", "", nil, nil, nil, err
	}

	var lines []string
	var kinds []string
	for _, opRaw := range opRaws {
		op, err := parseFields(opRaw)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		if err := onlyFields(op, "operation", 1, 2, 3, 5); err != nil {
			return "", "", nil, nil, nil, err
		}
		kind, err := oneString(op, 1)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		oRaw, err := oneBytes(op, 3)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		oFields, err := parseFields(oRaw)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		oname, err := oneString(oFields, 1)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		oVtRaw, err := oneBytes(oFields, 2)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		odims, err := milTensorType(oVtRaw)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		attrRaws, err := manyBytes(op, 5)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		attrs, _, err := parseMapEntries(attrRaws)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		nameAttrRaw, ok := attrs["name"]
		if !ok {
			return "", "", nil, nil, nil, fmt.Errorf("coremlc: operation %s missing name attribute", kind)
		}
		na1, err := parseFields(nameAttrRaw)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		na2Raw, err := oneBytes(na1, 3)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		na2, err := parseFields(na2Raw)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		na3Raw, err := oneBytes(na2, 1)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		na3, err := parseFields(na3Raw)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		na4Raw, err := oneBytes(na3, 4)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		na4, err := parseFields(na4Raw)
		if err != nil {
			return "", "", nil, nil, nil, err
		}
		name, err := oneString(na4, 1)
		if err != nil {
			return "", "", nil, nil, nil, err
		}

		switch kind {
		case "const":
			if len(attrs) != 2 || name != oname {
				return "", "", nil, nil, nil, errors.New("coremlc: const attributes beyond name and val")
			}
			valRaw, ok := attrs["val"]
			if !ok {
				return "", "", nil, nil, nil, errors.New("coremlc: const missing val attribute")
			}
			val, err := parseFields(valRaw)
			if err != nil {
				return "", "", nil, nil, nil, err
			}
			if err := onlyFields(val, "const value", 2, 3, 5); err != nil {
				return "", "", nil, nil, nil, err
			}
			var blobRaw []byte
			hasBlob := false
			for _, f := range val {
				if f.num == 5 {
					if f.wire != 2 {
						return "", "", nil, nil, nil, errors.New("coremlc: const blob expected wire type 2")
					}
					blobRaw = f.raw
					hasBlob = true
					break
				}
			}
			var body string
			if hasBlob {
				bf, err := parseFields(blobRaw)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				bpath, err := oneString(bf, 1)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				boff, err := oneUint(bf, 2)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				body = fmt.Sprintf("BLOBFILE(path = %s, offset = tensor<uint64, []>(%d))", milStringVal(bpath), boff)
			} else {
				immRaw, err := oneBytes(val, 3)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				imm, err := parseFields(immRaw)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				tvRaw, err := oneBytes(imm, 1)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				tv, err := parseFields(tvRaw)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				flRaw, err := oneBytes(tv, 1)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				fl, err := parseFields(flRaw)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				fbytes, err := oneBytes(fl, 1)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				if len(fbytes)%4 != 0 {
					return "", "", nil, nil, nil, errors.New("coremlc: const float32 payload length not divisible by 4")
				}
				fstrs := make([]string, 0, len(fbytes)/4)
				for i := 0; i < len(fbytes); i += 4 {
					fv := math.Float32frombits(binary.LittleEndian.Uint32(fbytes[i : i+4]))
					hs, err := hexFloatPython(fv)
					if err != nil {
						return "", "", nil, nil, nil, err
					}
					fstrs = append(fstrs, hs)
				}
				body = "[" + strings.Join(fstrs, ", ") + "]"
			}
			tt := formatTensorType(odims)
			lines = append(lines, fmt.Sprintf("%s %s = const()[name = %s, val = %s(%s)];", tt, oname, milStringVal(name), tt, body))
		case "linear", "relu":
			if len(attrs) != 1 {
				return "", "", nil, nil, nil, fmt.Errorf("coremlc: %s: attributes beyond name", kind)
			}
			argRaws, err := manyBytes(op, 2)
			if err != nil {
				return "", "", nil, nil, nil, err
			}
			argMap, _, err := parseMapEntries(argRaws)
			if err != nil {
				return "", "", nil, nil, nil, err
			}
			argKeys := make([]string, 0, len(argMap))
			for k := range argMap {
				argKeys = append(argKeys, k)
			}
			sort.Strings(argKeys)
			argParts := make([]string, 0, len(argKeys))
			for _, k := range argKeys {
				af, err := parseFields(argMap[k])
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				b1Raw, err := oneBytes(af, 1)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				b1, err := parseFields(b1Raw)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				aname, err := oneString(b1, 1)
				if err != nil {
					return "", "", nil, nil, nil, err
				}
				argParts = append(argParts, fmt.Sprintf("%s = %s", k, aname))
			}
			tt := formatTensorType(odims)
			lines = append(lines, fmt.Sprintf("%s %s = %s(%s)[name = %s];", tt, oname, kind, strings.Join(argParts, ", "), milStringVal(name)))
		default:
			return "", "", nil, nil, nil, fmt.Errorf("coremlc: operation %q is not covered", kind)
		}
		kinds = append(kinds, kind)
	}

	var b strings.Builder
	fmt.Fprintf(&b, "program(1.0)\n%s\n{\n    func main<ios16>(%s %s) {\n", buildInfo, formatTensorType(xd), xn)
	for _, l := range lines {
		fmt.Fprintf(&b, "            %s\n", l)
	}
	fmt.Fprintf(&b, "        } -> (%s);\n}", strings.Join(outs, ", "))
	return b.String(), xn, xd, outs, kinds, nil
}

// CompilePackage compiles an ML Program (.mlpackage directory) into its
// .mlmodelc file map.
func CompilePackage(pkgDir string, name string, xcodeVer string) (map[string][]byte, error) {
	if xcodeVer != "" && xcodeVer != "26" && xcodeVer != "27" {
		return nil, fmt.Errorf("coremlc: INIX_COREML_XCODE must be 26 or 27, got %q", xcodeVer)
	}
	modelPath := filepath.Join(pkgDir, "Data", "com.apple.CoreML", "model.mlmodel")
	data, err := os.ReadFile(modelPath)
	if err != nil {
		return nil, fmt.Errorf("coremlc: read %s: %w", modelPath, err)
	}
	top, err := parseFields(data)
	if err != nil {
		return nil, err
	}
	if err := onlyFields(top, "model", 1, 2, 502); err != nil {
		return nil, err
	}
	specVer, err := oneUint(top, 1)
	if err != nil {
		return nil, err
	}
	if specVer != 7 {
		return nil, errors.New("coremlc: only specification version 7 (iOS 16) is covered for an ML Program")
	}
	desc, inFeat, outFeat, err := readDescription(top)
	if err != nil {
		return nil, err
	}
	if inFeat.dtype != float32ArrType || outFeat.dtype != float32ArrType {
		return nil, errors.New("coremlc: only float32 multi-array features are covered")
	}
	progRaw, err := oneBytes(top, 502)
	if err != nil {
		return nil, err
	}
	text, xn, xd, outs, kinds, err := buildMILText(progRaw, xcodeVer)
	if err != nil {
		return nil, err
	}
	linearCount, reluCount := 0, 0
	for _, k := range kinds {
		switch k {
		case "linear":
			linearCount++
		case "relu":
			reluCount++
		}
	}
	dimsEqual := len(xd) == len(inFeat.shape)
	if dimsEqual {
		for i := range xd {
			if xd[i] != inFeat.shape[i] {
				dimsEqual = false
				break
			}
		}
	}
	if xn != inFeat.name || len(outs) != 1 || outs[0] != outFeat.name || !dimsEqual || linearCount != 1 || reluCount != 1 {
		return nil, errors.New("coremlc: the program must be linear then relu over the described input and output")
	}

	files := map[string][]byte{"model.mil": []byte(text)}
	wdir := filepath.Join(pkgDir, "Data", "com.apple.CoreML", "weights")
	entries, err := os.ReadDir(wdir)
	if err != nil {
		return nil, fmt.Errorf("coremlc: read weights dir %s: %w", wdir, err)
	}
	sort.Slice(entries, func(i, j int) bool { return entries[i].Name() < entries[j].Name() })
	for _, e := range entries {
		if e.IsDir() {
			return nil, fmt.Errorf("coremlc: unsupported subdirectory %q in weights dir", e.Name())
		}
		wb, err := os.ReadFile(filepath.Join(wdir, e.Name()))
		if err != nil {
			return nil, fmt.Errorf("coremlc: read weight %s: %w", e.Name(), err)
		}
		files["weights/"+e.Name()] = wb
	}

	makeSchema := func(n string, dims []uint64) orderedDict {
		strs := make([]string, len(dims))
		for i, d := range dims {
			strs[i] = strconv.FormatUint(d, 10)
		}
		return orderedDict{items: []kvItem{
			{key: "hasShapeFlexibility", val: "0"},
			{key: "isOptional", val: "0"},
			{key: "dataType", val: "Float32"},
			{key: "formattedType", val: "MultiArray (Float32 " + strings.Join(strs, " × ") + ")"},
			{key: "shortDescription", val: ""},
			{key: "shape", val: "[" + strings.Join(strs, ", ") + "]"},
			{key: "name", val: n},
			{key: "type", val: "MultiArray"},
		}}
	}
	metaObj := []any{orderedDict{items: []kvItem{
		{key: "metadataOutputVersion", val: "3.0"},
		{key: "storagePrecision", val: "Float32"},
		{key: "outputSchema", val: []any{makeSchema(outFeat.name, outFeat.shape)}},
		{key: "modelParameters", val: []any{}},
		{key: "specificationVersion", val: 7},
		{key: "mlProgramOperationTypeHistogram", val: orderedDict{items: []kvItem{
			{key: "Ios16.linear", val: 1},
			{key: "Ios16.relu", val: 1},
		}}},
		{key: "computePrecision", val: "Float32"},
		{key: "isUpdatable", val: "0"},
		{key: "stateSchema", val: []any{}},
		{key: "availability", val: availabilityDict("16.0", "13.0", "16.0", "9.0")},
		{key: "modelType", val: orderedDict{items: []kvItem{{key: "name", val: "MLModelType_mlProgram"}}}},
		{key: "userDefinedMetadata", val: orderedDict{}},
		{key: "inputSchema", val: []any{makeSchema(inFeat.name, inFeat.shape)}},
		{key: "generatedClassName", val: name},
		{key: "method", val: "predict"},
	}}}
	metaStr, err := formatAppleJSON(metaObj, 0)
	if err != nil {
		return nil, err
	}
	files["metadata.json"] = []byte(metaStr)

	var tail []byte
	appendU64LE(&tail, 502)
	appendU64LE(&tail, 0)
	files["coremldata.bin"] = encodeCoreMLData(mlPre, desc, tail)
	files["analytics/coremldata.bin"] = encodeAnalytics([]byteKV{
		{k: []byte("containsCustomLayer"), v: []byte("0")},
		{k: []byte("modelDimension"), v: []byte("0")},
	}, "model", data)

	return files, nil
}
