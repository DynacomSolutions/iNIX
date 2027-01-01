package scntool

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"math"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// CompileOptions controls how scntool compiles a COLLADA .dae file into a .scn archive.
type CompileOptions struct {
	InputPath  string
	OutputPath string
	Format     string
	XcodeVer   string
}

// vec3LE encodes three float32 values in little-endian IEEE-754 layout (simd_float3 / SCNVector3).
func vec3LE(x, y, z float32) []byte {
	var b [12]byte
	binary.LittleEndian.PutUint32(b[0:4], math.Float32bits(x))
	binary.LittleEndian.PutUint32(b[4:8], math.Float32bits(y))
	binary.LittleEndian.PutUint32(b[8:12], math.Float32bits(z))
	return b[:]
}

// vec4LE encodes four float32 values in little-endian IEEE-754 layout (simd_float4 / SCNVector4).
func vec4LE(x, y, z, w float32) []byte {
	var b [16]byte
	binary.LittleEndian.PutUint32(b[0:4], math.Float32bits(x))
	binary.LittleEndian.PutUint32(b[4:8], math.Float32bits(y))
	binary.LittleEndian.PutUint32(b[8:12], math.Float32bits(z))
	binary.LittleEndian.PutUint32(b[12:16], math.Float32bits(w))
	return b[:]
}

// buildFogColorArchive builds the embedded NSKeyedArchiver NSColor binary plist
// matching Apple SceneKit's default white fogColor (sRGB IEC61966-2.1).
func buildFogColorArchive() ([]byte, error) {
	colorSpaceClass := map[string]any{
		"$classname": "NSColorSpace",
		"$classes":   []any{"NSColorSpace", "NSObject"},
	}
	colorClass := map[string]any{
		"$classname": "NSColor",
		"$classes":   []any{"NSColor", "NSObject"},
	}
	colorSpaceObj := map[string]any{
		"$class":    UID(4),
		"NSICC":     UID(3),
		"NSSpaceID": int64(14),
	}
	colorObj := map[string]any{
		"$class":             UID(5),
		"NSColorSpace":       int64(1),
		"NSComponents":       []byte("1 1 1 1"),
		"NSCustomColorSpace": UID(2),
		"NSLinearExposure":   []byte("0"),
		"NSRGB":              []byte("1 1 1\x00"),
	}
	archive := map[string]any{
		"$version":  int64(100000),
		"$archiver": "NSKeyedArchiver",
		"$top":      map[string]any{"root": UID(1)},
		"$objects": []any{
			"$null",
			colorObj,
			colorSpaceObj,
			sRGBProfile(),
			colorSpaceClass,
			colorClass,
		},
	}
	return EncodeBPlist(archive)
}

// fileURLString builds a properly percent-encoded file:// URL string for inputPath.
func fileURLString(inputPath string) (string, error) {
	absPath, err := filepath.Abs(inputPath)
	if err != nil {
		return "", fmt.Errorf("scntool: resolve input path %q: %w", inputPath, err)
	}
	slashPath := filepath.ToSlash(absPath)
	if !strings.HasPrefix(slashPath, "/") {
		slashPath = "/" + slashPath
	}
	u := &url.URL{
		Scheme: "file",
		Path:   slashPath,
	}
	return u.String(), nil
}

// BuildSCNArchive converts a validated COLLADA Scene AST into an Apple SceneKit
// NSKeyedArchiver binary plist matching Xcode 27.3 scntool output.
func BuildSCNArchive(scene *Scene, inputPath string) ([]byte, error) {
	if scene == nil {
		return nil, fmt.Errorf("scntool: nil scene")
	}

	var upX, upY, upZ float32
	switch scene.UpAxis {
	case UpAxisY, "":
		upX, upY, upZ = 0, 1, 0
	case UpAxisZ:
		upX, upY, upZ = 0, 0, 1
	case UpAxisX:
		upX, upY, upZ = 1, 0, 0
	default:
		return nil, fmt.Errorf("scntool: unsupported up_axis %q", scene.UpAxis)
	}

	fogColorData, err := buildFogColorArchive()
	if err != nil {
		return nil, fmt.Errorf("scntool: encode fogColor: %w", err)
	}
	srcURL, err := fileURLString(inputPath)
	if err != nil {
		return nil, err
	}

	maxAniso := float64(math.Float32frombits(0x7f7fffff)) // FLT_MAX as float64: 3.4028234663852886e+38

	scnScene := map[string]any{
		"$class":                               UID(14),
		"background":                           UID(6),
		"endTime":                              float64(0.0),
		"environment":                          UID(8),
		"fogColor":                             UID(9),
		"fogDensityExponent":                   float64(1.0),
		"fogEndDistance":                       float64(0.0),
		"fogStartDistance":                     float64(0.0),
		"frameRate":                            float64(60.0),
		"paused":                               false,
		"rootNode":                             UID(2),
		"screenSpaceReflectionMaximumDistance": float64(1000.0),
		"screenSpaceReflectionSampleCount":     int64(64),
		"screenSpaceReflectionStride":          float64(8.0),
		"sourceURL":                            UID(11),
		"startTime":                            float64(0.0),
		"upAxis":                               vec3LE(upX, upY, upZ),
		"version":                              int64(1),
		"wantsScreenSpaceReflection":           false,
	}
	rootNode := map[string]any{
		"$class":          UID(5),
		"castsShadow":     true,
		"categoryBitMask": int64(1),
		"childNodes":      UID(3),
		"depthPrePass":    false,
		"hidden":          false,
		"movabilityHint":  int64(0),
		"opacity":         float64(1.0),
		"orientation":     vec4LE(0, 0, 0, 1),
		"paused":          false,
		"position":        vec3LE(0, 0, 0),
		"renderingOrder":  int64(0),
		"rotation":        vec4LE(0, 0, 0, 0),
		"scale":           vec3LE(1, 1, 1),
	}
	childNodes := map[string]any{
		"$class":     UID(4),
		"NS.objects": []any{},
	}
	nsArrayClass := map[string]any{
		"$classes":   []any{"NSArray", "NSObject"},
		"$classname": "NSArray",
	}
	scnNodeClass := map[string]any{
		"$classes":   []any{"SCNNode", "NSObject"},
		"$classname": "SCNNode",
	}
	background := map[string]any{
		"$class":                  UID(7),
		"intensity":               float64(1.0),
		"isCommonProfileProperty": int64(0),
		"magnificationFilter":     int64(2),
		"mappingChannel":          int64(0),
		"maxAnisotropy":           maxAniso,
		"minificationFilter":      int64(2),
		"mipFilter":               int64(1),
		"parent":                  UID(1),
		"propertyType":            int64(15),
		"wrapS":                   int64(1),
		"wrapT":                   int64(1),
	}
	matPropClass := map[string]any{
		"$classes":   []any{"SCNMaterialProperty", "NSObject"},
		"$classname": "SCNMaterialProperty",
	}
	environment := map[string]any{
		"$class":                  UID(7),
		"intensity":               float64(1.0),
		"isCommonProfileProperty": int64(0),
		"magnificationFilter":     int64(2),
		"mappingChannel":          int64(0),
		"maxAnisotropy":           maxAniso,
		"minificationFilter":      int64(2),
		"mipFilter":               int64(1),
		"parent":                  UID(1),
		"propertyType":            int64(13),
		"wrapS":                   int64(1),
		"wrapT":                   int64(1),
	}
	fogColor := map[string]any{
		"$class":  UID(10),
		"NS.data": fogColorData,
	}
	mutableDataClass := map[string]any{
		"$classes":   []any{"NSMutableData", "NSData", "NSObject"},
		"$classname": "NSMutableData",
	}
	sourceURLObj := map[string]any{
		"$class":      UID(13),
		"NS.base":     UID(0),
		"NS.relative": UID(12),
	}
	nsURLClass := map[string]any{
		"$classes":   []any{"NSURL", "NSObject"},
		"$classname": "NSURL",
	}
	scnSceneClass := map[string]any{
		"$classes":   []any{"SCNScene", "NSObject"},
		"$classname": "SCNScene",
	}

	archive := map[string]any{
		"$archiver": "NSKeyedArchiver",
		"$objects": []any{
			"$null",
			scnScene,
			rootNode,
			childNodes,
			nsArrayClass,
			scnNodeClass,
			background,
			matPropClass,
			environment,
			fogColor,
			mutableDataClass,
			sourceURLObj,
			srcURL,
			nsURLClass,
			scnSceneClass,
		},
		"$top":     map[string]any{"root": UID(1)},
		"$version": int64(100000),
	}
	return EncodeBPlist(archive)
}

// Compile reads a COLLADA .dae file, validates it, builds a SceneKit .scn
// NSKeyedArchiver binary plist, and writes the output atomically using a
// random temp file (os.CreateTemp with O_CREATE|O_EXCL) + os.Rename.
func Compile(opts CompileOptions) error {
	if opts.InputPath == "" {
		return fmt.Errorf("scntool: missing --convert input path")
	}
	if opts.OutputPath == "" {
		return fmt.Errorf("scntool: missing --output path")
	}
	format := strings.ToLower(strings.TrimSpace(opts.Format))
	if format == "" {
		format = "scn"
	}
	if format != "scn" {
		return fmt.Errorf("scntool: unsupported --format %q (only \"scn\" is supported)", opts.Format)
	}
	if opts.XcodeVer != "" && opts.XcodeVer != "27.3" {
		return fmt.Errorf("scntool: unsupported --xcode version %q (supported: 27.3)", opts.XcodeVer)
	}

	raw, err := os.ReadFile(opts.InputPath)
	if err != nil {
		return fmt.Errorf("scntool: read %s: %w", opts.InputPath, err)
	}
	scene, err := ParseCOLLADA(raw)
	if err != nil {
		return err
	}
	scnBytes, err := BuildSCNArchive(scene, opts.InputPath)
	if err != nil {
		return err
	}
	return writeFileAtomic(opts.OutputPath, scnBytes, 0o644)
}

// writeFileAtomic safely writes data to path via os.CreateTemp (O_CREATE|O_EXCL)
// in the same directory followed by os.Rename so symlinks/hardlinks or partial
// writes can never corrupt or hijack the destination.
func writeFileAtomic(path string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return fmt.Errorf("scntool: create output dir %s: %w", dir, err)
	}
	tmp, err := os.CreateTemp(dir, ".inix-scn-*.tmp")
	if err != nil {
		return fmt.Errorf("scntool: create temp file in %s: %w", dir, err)
	}
	tmpName := tmp.Name()
	keepTmp := false
	defer func() {
		if !keepTmp {
			_ = os.Remove(tmpName)
		}
	}()

	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("scntool: write temp file %s: %w", tmpName, err)
	}
	if err := tmp.Chmod(perm); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("scntool: chmod temp file %s: %w", tmpName, err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("scntool: close temp file %s: %w", tmpName, err)
	}
	if err := os.Rename(tmpName, path); err != nil {
		return fmt.Errorf("scntool: rename %s to %s: %w", tmpName, path, err)
	}
	keepTmp = true
	return nil
}

// CanonicalSCNData decodes a SceneKit .scn binary plist, normalises volatile
// file://.../<basename>.dae sourceURL strings to file:///<basename>.dae,
// normalises -0.0 to +0.0, sorts dictionary keys by UTF-8 byte order, and
// serialises into the exact deterministic tagged binary format implemented by
// PRCanonicalSCNData in apps/inix-parity-runner/Sources/Checks.m.
func CanonicalSCNData(scnBytes []byte) ([]byte, error) {
	root, err := DecodeBPlist(scnBytes)
	if err != nil {
		return nil, err
	}
	var out []byte
	out = append(out, "INIXSCN1"...)
	if err := encodeCanonicalValue(&out, root); err != nil {
		return nil, err
	}
	return out, nil
}

// CanonicalSCNSHA256 returns the lowercase hex SHA-256 of CanonicalSCNData(scnBytes).
func CanonicalSCNSHA256(scnBytes []byte) (string, error) {
	canon, err := CanonicalSCNData(scnBytes)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(canon)
	return hex.EncodeToString(sum[:]), nil
}

func normalizeSourceURL(s string) string {
	if strings.HasPrefix(s, "file://") && strings.HasSuffix(strings.ToLower(s), ".dae") {
		if idx := strings.LastIndexByte(s, '/'); idx >= 0 && idx+1 < len(s) {
			return "file:///" + s[idx+1:]
		}
	}
	return s
}

func appendU64BE(out *[]byte, v uint64) {
	var b [8]byte
	binary.BigEndian.PutUint64(b[:], v)
	*out = append(*out, b[:]...)
}

func encodeCanonicalValue(out *[]byte, v any) error {
	switch val := v.(type) {
	case bool:
		if val {
			*out = append(*out, 'B', 1)
		} else {
			*out = append(*out, 'B', 0)
		}
	case int64:
		*out = append(*out, 'I')
		appendU64BE(out, uint64(val))
	case float64:
		if val == 0 {
			val = 0 // normalize -0.0 to +0.0
		}
		*out = append(*out, 'F')
		appendU64BE(out, math.Float64bits(val))
	case string:
		norm := normalizeSourceURL(val)
		*out = append(*out, 'S')
		appendU64BE(out, uint64(len(norm)))
		*out = append(*out, norm...)
	case []byte:
		if len(val) >= 8 && string(val[:8]) == "bplist00" {
			if nested, err := DecodeBPlist(val); err == nil {
				*out = append(*out, 'P')
				return encodeCanonicalValue(out, nested)
			}
		}
		*out = append(*out, 'D')
		appendU64BE(out, uint64(len(val)))
		*out = append(*out, val...)
	case time.Time:
		secs := float64(val.UnixNano())/1e9 - float64(time.Date(2001, 1, 1, 0, 0, 0, 0, time.UTC).UnixNano())/1e9
		if secs == 0 {
			secs = 0
		}
		*out = append(*out, 'T')
		appendU64BE(out, math.Float64bits(secs))
	case []any:
		*out = append(*out, 'A')
		appendU64BE(out, uint64(len(val)))
		for _, elem := range val {
			if err := encodeCanonicalValue(out, elem); err != nil {
				return err
			}
		}
	case map[string]any:
		keys := make([]string, 0, len(val))
		for k := range val {
			keys = append(keys, k)
		}
		// UTF-8 byte order sort (matches Go's default string comparison).
		sort.Strings(keys)
		*out = append(*out, 'M')
		appendU64BE(out, uint64(len(keys)))
		for _, k := range keys {
			*out = append(*out, 'K')
			appendU64BE(out, uint64(len(k)))
			*out = append(*out, k...)
			if err := encodeCanonicalValue(out, val[k]); err != nil {
				return err
			}
		}
	default:
		return fmt.Errorf("canonical: unsupported type %T", v)
	}
	return nil
}
