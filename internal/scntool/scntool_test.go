package scntool

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const (
	minimalFixtureDAE = `<?xml version="1.0" encoding="utf-8"?><COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1"><asset><up_axis>Y_UP</up_axis></asset><library_visual_scenes><visual_scene id="Scene" name="Scene"/></library_visual_scenes><scene><instance_visual_scene url="#Scene"/></scene></COLLADA>
`
	// Pinned canonical SHA-256 of the M3 Max Xcode 27.3 (27C47) capture compiled from f.dae.
	pinnedAppleCaptureCanonicalFDae = "723dae66842e80923c847ad840eb531afde681747e545fee611ddb3ad68da0ef"
	// Pinned canonical SHA-256 for the Parity Runner's fixture.dae filename.
	pinnedCanonicalFixtureDae = "58397fb73f8391b3c670be6fa80fcce74736f63fed8092eedcc493d1b1791aeb"
)

func TestSRGBProfileMatchesPublishedSHA256(t *testing.T) {
	prof := sRGBProfile()
	if len(prof) != 3144 {
		t.Fatalf("expected 3144-byte sRGB ICC profile, got %d", len(prof))
	}
	sum := sha256.Sum256(prof)
	got := hex.EncodeToString(sum[:])
	want := "2b3aa1645779a9e634744faf9b01e9102b0c9b88fd6deced7934df86b949af7e"
	if got != want {
		t.Fatalf("sRGB ICC profile SHA-256 mismatch: got %s want %s", got, want)
	}
}

func TestParseCOLLADAValidation(t *testing.T) {
	scene, err := ParseCOLLADA([]byte(minimalFixtureDAE))
	if err != nil {
		t.Fatalf("unexpected error for minimal fixture: %v", err)
	}
	if scene.UpAxis != UpAxisY {
		t.Fatalf("expected Y_UP, got %q", scene.UpAxis)
	}
	if scene.ActiveScene != "Scene" {
		t.Fatalf("expected active scene Scene, got %q", scene.ActiveScene)
	}

	cases := []struct {
		name string
		xml  string
	}{
		{"empty", ""},
		{"malformed", "<COLLADA><asset></COLLADA>"},
		{"wrong root", "<plist version=\"1.0\"></plist>"},
		{"wrong namespace", `<COLLADA xmlns="http://example.com/other" version="1.4.1"/>`},
		{"bad up_axis", `<COLLADA version="1.4.1"><asset><up_axis>W_UP</up_axis></asset></COLLADA>`},
		{"dangling scene ref", `<COLLADA version="1.4.1"><library_visual_scenes><visual_scene id="A"/></library_visual_scenes><scene><instance_visual_scene url="#B"/></scene></COLLADA>`},
		{"non-empty node", `<COLLADA version="1.4.1"><library_visual_scenes><visual_scene id="Scene"><node id="Cube"/></visual_scene></library_visual_scenes><scene><instance_visual_scene url="#Scene"/></scene></COLLADA>`},
		{"prefixed c:node never dropped", `<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" xmlns:c="http://example.com/custom" version="1.4.1"><library_visual_scenes><visual_scene id="Scene"><c:node id="Cube"/></visual_scene></library_visual_scenes><scene><instance_visual_scene url="#Scene"/></scene></COLLADA>`},
		{"unsupported top-level library", `<COLLADA version="1.4.1"><library_geometries/></COLLADA>`},
		{"trailing element after root", `<COLLADA version="1.4.1"></COLLADA><extra/>`},
		{"trailing text after root", `<COLLADA version="1.4.1"></COLLADA>trailing`},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := ParseCOLLADA([]byte(tc.xml)); err == nil {
				t.Fatalf("expected error for %s, got nil", tc.name)
			}
		})
	}
}

func TestCanonicalParityWithAppleCapture(t *testing.T) {
	tmp := t.TempDir()
	inPath := filepath.Join(tmp, "f.dae")
	outPath := filepath.Join(tmp, "f.scn")
	if err := os.WriteFile(inPath, []byte(minimalFixtureDAE), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := Compile(CompileOptions{
		InputPath:  inPath,
		OutputPath: outPath,
		Format:     "scn",
		XcodeVer:   "27.3",
	}); err != nil {
		t.Fatalf("compile f.dae: %v", err)
	}
	goBytes, err := os.ReadFile(outPath)
	if err != nil {
		t.Fatal(err)
	}
	goHash, err := CanonicalSCNSHA256(goBytes)
	if err != nil {
		t.Fatalf("canonicalize Go output: %v", err)
	}
	if goHash != pinnedAppleCaptureCanonicalFDae {
		t.Fatalf("canonical SHA-256 mismatch vs pinned Xcode 27.3 capture (f.dae):\n  Go:     %s\n  Pinned: %s", goHash, pinnedAppleCaptureCanonicalFDae)
	}

	// Optional live comparison against a locally supplied Xcode 27.3 capture.
	if capturePath := os.Getenv("INIX_SCNTOOL_CAPTURE_PATH"); capturePath != "" {
		appleBytes, err := os.ReadFile(capturePath)
		if err != nil {
			t.Fatalf("read INIX_SCNTOOL_CAPTURE_PATH: %v", err)
		}
		appleHash, err := CanonicalSCNSHA256(appleBytes)
		if err != nil {
			t.Fatalf("canonicalize Apple capture: %v", err)
		}
		if goHash != appleHash {
			t.Fatalf("canonical SHA-256 mismatch vs Apple Xcode 27.3 capture:\n  Go:    %s\n  Apple: %s", goHash, appleHash)
		}
	}

	// Always verify the Parity Runner's fixture.dae canonical SHA-256 and oracle-digests.json entry.
	fixIn := filepath.Join(tmp, "fixture.dae")
	fixOut := filepath.Join(tmp, "fixture.scn")
	if err := os.WriteFile(fixIn, []byte(minimalFixtureDAE), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := Compile(CompileOptions{
		InputPath:  fixIn,
		OutputPath: fixOut,
		Format:     "scn",
		XcodeVer:   "27.3",
	}); err != nil {
		t.Fatalf("compile fixture.dae: %v", err)
	}
	fixBytes, err := os.ReadFile(fixOut)
	if err != nil {
		t.Fatal(err)
	}
	fixHash, err := CanonicalSCNSHA256(fixBytes)
	if err != nil {
		t.Fatalf("canonicalize fixture.scn: %v", err)
	}
	if fixHash != pinnedCanonicalFixtureDae {
		t.Fatalf("fixture.dae canonical SHA-256 mismatch:\n  Go:     %s\n  Pinned: %s", fixHash, pinnedCanonicalFixtureDae)
	}

	manifestPath := filepath.Join("..", "..", "apps", "inix-parity-runner", "Resources", "fixtures", "oracle-digests.json")
	manifestBytes, err := os.ReadFile(manifestPath)
	if err != nil {
		t.Fatalf("read oracle-digests.json: %v", err)
	}
	var manifest struct {
		Oracles struct {
			SCNTool struct {
				ExpectedByXcode map[string]string `json:"expected_sha256_by_xcode"`
			} `json:"scntool"`
		} `json:"oracles"`
	}
	if err := json.Unmarshal(manifestBytes, &manifest); err != nil {
		t.Fatalf("parse oracle-digests.json: %v", err)
	}
	if got := manifest.Oracles.SCNTool.ExpectedByXcode["27.3"]; got != fixHash {
		t.Fatalf("oracle-digests.json scntool 27.3 mismatch: manifest=%s computed=%s", got, fixHash)
	}
}

func TestCanonicalInnerFogColorMatchesCapture(t *testing.T) {
	capturePath := os.Getenv("INIX_SCNTOOL_CAPTURE_PATH")
	if capturePath == "" {
		t.Skip("INIX_SCNTOOL_CAPTURE_PATH not set")
	}
	appleBytes, err := os.ReadFile(capturePath)
	if err != nil {
		t.Fatalf("read INIX_SCNTOOL_CAPTURE_PATH: %v", err)
	}
	appleTop, err := DecodeBPlist(appleBytes)
	if err != nil {
		t.Fatal(err)
	}
	appleObjs := appleTop.(map[string]any)["$objects"].([]any)
	appleFog := appleObjs[9].(map[string]any)["NS.data"].([]byte)
	appleFogCanon, err := CanonicalSCNData(appleFog)
	if err != nil {
		t.Fatal(err)
	}

	goFog, err := buildFogColorArchive()
	if err != nil {
		t.Fatal(err)
	}
	goFogCanon, err := CanonicalSCNData(goFog)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(appleFogCanon, goFogCanon) {
		t.Fatalf("inner fogColor canonical bytes differ (apple=%d go=%d)", len(appleFogCanon), len(goFogCanon))
	}
}

func TestCanonicalNormalizesNegZeroAndSourceURLAndUTF8Order(t *testing.T) {
	negZero := math.Copysign(0, -1)
	var b1, b2 []byte
	if err := encodeCanonicalValue(&b1, negZero); err != nil {
		t.Fatal(err)
	}
	if err := encodeCanonicalValue(&b2, float64(0)); err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(b1, b2) {
		t.Fatalf("-0.0 and +0.0 did not canonicalize identically")
	}

	if got := normalizeSourceURL("file:///var/folders/abc/f.dae"); got != "file:///f.dae" {
		t.Fatalf("unexpected normalized URL: %s", got)
	}
	if got := normalizeSourceURL("file:///tmp/my%20dir/fixture.dae"); got != "file:///fixture.dae" {
		t.Fatalf("unexpected normalized URL: %s", got)
	}

	// Ensure CF$UID maps remain intact during encoding (never dropped).
	var uidBuf []byte
	if err := encodeCanonicalValue(&uidBuf, map[string]any{"CF$UID": int64(42)}); err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(uidBuf, []byte("CF$UID")) {
		t.Fatalf("CF$UID key missing from canonical encoding")
	}
}

func TestWriteFileAtomicSafeAgainstSymlink(t *testing.T) {
	dir := t.TempDir()
	target := filepath.Join(dir, "victim.txt")
	if err := os.WriteFile(target, []byte("KEEP_ME"), 0o644); err != nil {
		t.Fatal(err)
	}
	linkPath := filepath.Join(dir, "out.scn")
	if err := os.Symlink(target, linkPath); err != nil {
		t.Fatal(err)
	}
	if err := writeFileAtomic(linkPath, []byte("NEW_CONTENT"), 0o644); err != nil {
		t.Fatal(err)
	}
	victim, err := os.ReadFile(target)
	if err != nil {
		t.Fatal(err)
	}
	if string(victim) != "KEEP_ME" {
		t.Fatalf("atomic write followed symlink and overwrote target: %q", string(victim))
	}
	got, err := os.ReadFile(linkPath)
	if err != nil {
		t.Fatal(err)
	}
	if string(got) != "NEW_CONTENT" {
		t.Fatalf("expected NEW_CONTENT at out.scn, got %q", string(got))
	}
}

func TestFileURLPercentEncoding(t *testing.T) {
	u, err := fileURLString("/tmp/hello world/fixture.dae")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(u, "file:///tmp/hello%20world/fixture.dae") {
		t.Fatalf("expected percent-encoded file URL, got %q", u)
	}
}

func TestCanonicalUnknownTypeReturnsError(t *testing.T) {
	var buf []byte
	if err := encodeCanonicalValue(&buf, struct{ X int }{1}); err == nil {
		t.Fatalf("expected error for unknown type, got nil")
	}
}
