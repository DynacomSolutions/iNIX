package applepack_test

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"encoding/json"
	"errors"
	"inix/inix/internal"
	"inix/inix/internal/applepack"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func writeFile(t *testing.T, p, body string, mode os.FileMode) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(p, []byte(body), mode); err != nil {
		t.Fatal(err)
	}
}

type syntheticMac struct {
	xcodeApp        string
	systemRoot      string
	cryptexRoot     string
	simRuntimeRoot  string
	metalAssetsRoot string
}

func makeSyntheticMac(t *testing.T) syntheticMac {
	t.Helper()
	base := t.TempDir()

	xcode := filepath.Join(base, "Applications", "Xcode.app")
	for _, plat := range []string{"MacOSX", "iPhoneOS", "iPhoneSimulator", "AppleTVOS"} {
		writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Platforms", plat+".platform", "Developer", "SDKs", plat+".sdk", "SDKSettings.json"), `{"Name":"`+plat+`"}`, 0o644)
		writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Platforms", plat+".platform", "Info.plist"), "<plist/>", 0o644)
	}
	// Toolchain libs, including swift/host which MUST be excluded.
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Toolchains", "XcodeDefault.xctoolchain", "usr", "lib", "swift", "macosx", "libswiftCore.tbd"), "tbd", 0o644)
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Toolchains", "XcodeDefault.xctoolchain", "usr", "lib", "swift", "host", "libHostPlugin.dylib"), "host-only", 0o644)
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Toolchains", "XcodeDefault.xctoolchain", "usr", "lib", "swift_static", "macosx", "libswiftCore.a"), "static", 0o644)
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Toolchains", "XcodeDefault.xctoolchain", "usr", "lib", "clang", "17", "lib", "darwin", "libclang_rt.ios.a"), "rt", 0o644)
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Toolchains", "XcodeDefault.xctoolchain", "usr", "bin", "metal"), "#!/bin/sh\n", 0o755)

	versionPlist := `<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
  <key>CFBundleShortVersionString</key><string>27.0</string>
  <key>ProductBuildVersion</key><string>17A100</string>
</dict></plist>`
	writeFile(t, filepath.Join(xcode, "Contents", "version.plist"), versionPlist, 0o644)

	// Consumer data & simulator developer files inside Xcode.
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "usr", "bin", "xctest"), "xctest-bin", 0o755)
	for _, name := range []string{"Testing", "_Testing_Foundation", "Unrelated"} {
		writeFile(t, filepath.Join(xcode, moduleInterface(name)), "interface of "+name, 0o644)
	}
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Platforms", "iPhoneSimulator.platform", "Developer", "Library", "Frameworks", "XCTest.framework", "XCTest"), "xctest-fw", 0o755)
	writeFile(t, filepath.Join(xcode, "Contents", "Developer", "Platforms", "iPhoneSimulator.platform", "Developer", "Library", "Frameworks", "XCTest.framework.dSYM", "ignored"), "dsym", 0o644)

	// System root files (subset of system.txt).
	sysRoot := filepath.Join(base, "sysroot")
	writeFile(t, filepath.Join(sysRoot, "usr", "lib", "dyld"), "dyld-bytes", 0o755)
	writeFile(t, filepath.Join(sysRoot, "System", "Library", "CoreServices", "SystemVersion.plist"), "<plist/>", 0o644)
	writeFile(t, filepath.Join(sysRoot, "usr", "sbin", "securityd"), "securityd", 0o755)
	// Safe relative symlink inside sysroot.
	fwDir := filepath.Join(sysRoot, "System", "Library", "Frameworks", "Foundation.framework")
	writeFile(t, filepath.Join(fwDir, "Versions", "C", "Foundation"), "foundation-bin", 0o755)
	if err := os.Symlink("C", filepath.Join(fwDir, "Versions", "Current")); err != nil {
		t.Fatal(err)
	}

	// Cryptex OS root.
	cryptexRoot := filepath.Join(base, "cryptex")
	writeFile(t, filepath.Join(cryptexRoot, "System", "Library", "dyld", "dyld_shared_cache_arm64e"), "cache-bytes", 0o644)
	writeFile(t, filepath.Join(cryptexRoot, "System", "Library", "dyld", "dyld_shared_cache_arm64e.map"), "/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit\n", 0o644)
	writeFile(t, filepath.Join(sysRoot, "System", "Library", "Frameworks", "AppKit.framework", "Versions", "C", "Resources", "Info.plist"), "<plist/>", 0o644)
	writeFile(t, filepath.Join(cryptexRoot, "System", "Library", "Frameworks", "WebKit.framework", "WebKit"), "webkit", 0o755)

	// Simulator runtime root.
	simVol := filepath.Join(base, "simvol", "iOS_27.0")
	simRT := filepath.Join(simVol, "Library", "Developer", "CoreSimulator", "Profiles", "Runtimes", "iOS 27.0.simruntime", "Contents", "Resources", "RuntimeRoot")
	writeFile(t, filepath.Join(simRT, "System", "Library", "CoreServices", "SystemVersion.plist"), "<plist/>", 0o644)
	writeFile(t, filepath.Join(simRT, "System", "Library", "Caches", "com.apple.dyld", "dyld_sim_shared_cache_arm64"), "sim-cache", 0o644)

	// Metal assets.
	metalAssets := filepath.Join(base, "metal-assets")
	writeFile(t, filepath.Join(metalAssets, "AssetData", "metal.metallib"), "metallib", 0o644)

	return syntheticMac{
		xcodeApp:        xcode,
		systemRoot:      sysRoot,
		cryptexRoot:     cryptexRoot,
		simRuntimeRoot:  simVol,
		metalAssetsRoot: metalAssets,
	}
}

func moduleInterface(name string) string {
	return filepath.Join("Contents/Developer/Platforms/MacOSX.platform/Developer/Library/Frameworks",
		name+".framework", "Versions/A/Modules", name+".swiftmodule", "arm64-apple-macos.swiftinterface")
}

func TestPackUnpackPostProcessAndDoctorRoundTrip(t *testing.T) {
	mac := makeSyntheticMac(t)

	var archive bytes.Buffer
	manifest, err := applepack.Pack(&archive, applepack.PackOptions{
		XcodePath:       mac.xcodeApp,
		SimRuntimePath:  mac.simRuntimeRoot,
		Components:      []string{"sdks", "dxroot", "simroot", "metal"},
		SystemRoot:      mac.systemRoot,
		CryptexOSRoot:   mac.cryptexRoot,
		MetalAssetsRoot: mac.metalAssetsRoot,
	})
	if err != nil {
		t.Fatalf("Pack failed: %v", err)
	}

	if manifest.Schema != applepack.ManifestSchema {
		t.Fatalf("expected schema %q, got %q", applepack.ManifestSchema, manifest.Schema)
	}
	if manifest.Xcode.ShortVersion != "27.0" || manifest.Xcode.ProductBuildVersion != "17A100" {
		t.Fatalf("unexpected Xcode metadata: %+v", manifest.Xcode)
	}
	if len(manifest.Components) != 4 {
		t.Fatalf("expected 4 components, got %d", len(manifest.Components))
	}
	// Verify swift/host and .dSYM were excluded.
	for _, f := range manifest.Files {
		if strings.Contains(f.Path, "swift/host") {
			t.Errorf("swift/host should be excluded, found %s", f.Path)
		}
		if strings.Contains(f.Path, ".dSYM") {
			t.Errorf(".dSYM should be excluded, found %s", f.Path)
		}
	}

	destRoot := t.TempDir()
	unpacked, err := applepack.Unpack(bytes.NewReader(archive.Bytes()), applepack.UnpackOptions{
		DestDir: destRoot,
	})
	if err != nil {
		t.Fatalf("Unpack failed: %v", err)
	}
	if unpacked.Schema != applepack.ManifestSchema {
		t.Fatalf("unpacked schema mismatch: %q", unpacked.Schema)
	}

	// A root with only the framework executable can run old bundles, but
	// cannot compile import Testing or the Foundation cross-import overlay.
	for _, name := range []string{"Testing", "_Testing_Foundation", "Unrelated"} {
		p := filepath.Join(destRoot, "dxroot", "Applications", filepath.Base(mac.xcodeApp), moduleInterface(name))
		b, err := os.ReadFile(p)
		if name == "Unrelated" {
			if !os.IsNotExist(err) {
				t.Errorf("unexpected unrelated Swift module %s (err=%v)", p, err)
			}
		} else if err != nil || string(b) != "interface of "+name {
			t.Errorf("Swift Testing interface %s did not survive pack and unpack: %v", p, err)
		}
	}
	// Verify relative symlink preserved.
	linkTarget, err := os.Readlink(filepath.Join(destRoot, "dxroot", "System", "Library", "Frameworks", "Foundation.framework", "Versions", "Current"))
	if err != nil || linkTarget != "C" {
		t.Fatalf("expected symlink target 'C', got %q (err=%v)", linkTarget, err)
	}

	// Patch with a stand-in for mkroot.py.
	postRes, err := applepack.PostProcess(applepack.PostProcessOptions{
		Root:       destRoot,
		Manifest:   unpacked,
		MkrootPath: "/fake/mkroot.py",
		RunCommand: func(string, ...string) error { return nil },
	})
	if err != nil {
		t.Fatalf("PostProcess failed: %v", err)
	}

	// Verify var/db/mds/messages has sticky 01777 permissions.
	mdsInfo, err := os.Stat(filepath.Join(destRoot, "dxroot", "var", "db", "mds", "messages"))
	if err != nil {
		t.Fatalf("stat mds messages: %v", err)
	}
	if mdsInfo.Mode()&os.ModeSticky == 0 {
		t.Errorf("expected sticky bit on var/db/mds/messages, got mode %v", mdsInfo.Mode())
	}

	// Verify .GlobalPreferences.plist was written in dxroot.
	prefsBytes, err := os.ReadFile(filepath.Join(destRoot, "dxroot", "Library", "Preferences", ".GlobalPreferences.plist"))
	if err != nil {
		t.Fatalf("read .GlobalPreferences.plist: %v", err)
	}
	if !bytes.HasPrefix(prefsBytes, []byte("bplist00")) || !bytes.Contains(prefsBytes, []byte("AppleShowScrollBars")) {
		t.Errorf("unexpected .GlobalPreferences.plist content: %q", string(prefsBytes))
	}

	// Verify bundles discovery created AppKit standard bundle symlinks.
	appKitCurrent, err := os.Readlink(filepath.Join(destRoot, "dxroot", "System", "Library", "Frameworks", "AppKit.framework", "Versions", "Current"))
	if err != nil || appKitCurrent != "C" {
		t.Errorf("expected AppKit Versions/Current -> C, got %q (err=%v)", appKitCurrent, err)
	}

	// Verify env.sh contents resolve dynamically against INIX_ROOT.
	envBytes, err := os.ReadFile(postRes.EnvFile)
	if err != nil {
		t.Fatalf("read env.sh: %v", err)
	}
	envText := string(envBytes)
	expectedLines := []string{
		"INIX_ROOT='" + destRoot + "'",
		`export INIX_LOCAL_ROOT="${INIX_ROOT}"`,
		`export INIX_SDK_MACOSX="${INIX_ROOT}/xcode-inputs/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk"`,
		`export INIX_SDK_IPHONEOS="${INIX_ROOT}/xcode-inputs/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"`,
		`export INIX_SDK_IPHONESIMULATOR="${INIX_ROOT}/xcode-inputs/sdks/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk"`,
		`export DXROOT="${INIX_ROOT}/dxroot"`,
		`export SIMROOT_HOME="${INIX_ROOT}/simroot"`,
		`export SIMROOT="${INIX_ROOT}/simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot"`,
		`export INIX_SIM_DEVELOPER="${INIX_ROOT}/simroot/Developer"`,
		`export INIX_METAL_ROOT="${INIX_ROOT}/metal"`,
	}
	for _, want := range expectedLines {
		if !strings.Contains(envText, want) {
			t.Errorf("env.sh missing %q\ngot:\n%s", want, envText)
		}
	}
	if strings.Contains(envText, "INIX_METAL_CACHE") {
		t.Errorf("env.sh must not export legacy INIX_METAL_CACHE\ngot:\n%s", envText)
	}

	// Verify sourcing env.sh on host (INIX_ROOT unset) vs inside container (INIX_ROOT=/inix-root).
	for _, tc := range []struct {
		name     string
		inixRoot string
		wantRoot string
	}{
		{"host default", "", destRoot},
		{"container override", "/inix-root", "/inix-root"},
	} {
		shCmd := exec.Command("/bin/sh", "-c", `. "$1"; printf '%s|%s|%s|%s' "$INIX_LOCAL_ROOT" "$INIX_SDK_MACOSX" "$DXROOT" "$SIMROOT"`, "sh", postRes.EnvFile)
		shCmd.Env = []string{"PATH=/usr/bin:/bin"}
		if tc.inixRoot != "" {
			shCmd.Env = append(shCmd.Env, "INIX_ROOT="+tc.inixRoot)
		}
		out, err := shCmd.CombinedOutput()
		if err != nil {
			t.Fatalf("source env.sh (%s): %v (%s)", tc.name, err, string(out))
		}
		want := strings.Join([]string{
			tc.wantRoot,
			filepath.Join(tc.wantRoot, "xcode-inputs", "sdks", "MacOSX.platform", "Developer", "SDKs", "MacOSX.sdk"),
			filepath.Join(tc.wantRoot, "dxroot"),
			filepath.Join(tc.wantRoot, "simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot"),
		}, "|")
		if string(out) != want {
			t.Errorf("source env.sh (%s): got %q, want %q", tc.name, string(out), want)
		}
	}

	// Run internal.RunDoctor on the unpacked root and verify all Apple SDKs, DXROOT, SIMROOT, and metal are OK.
	rep, err := internal.RunDoctor(internal.DoctorOptions{
		Root:      destRoot,
		Component: "all",
		Getenv:    func(string) string { return "" },
		LookPath:  func(string) (string, error) { return "", errors.New("not on PATH") },
	})
	if err != nil {
		t.Fatalf("RunDoctor failed: %v", err)
	}

	mustBeOK := []string{
		"MacOSX.sdk",
		"iPhoneOS.sdk",
		"iPhoneSimulator.sdk",
		"version.plist",
		"DXROOT",
		"SIMROOT",
		"metal",
	}
	checks := map[string]internal.DoctorCheck{}
	for _, c := range rep.Checks {
		checks[c.Name] = c
	}
	for _, name := range mustBeOK {
		c, ok := checks[name]
		if !ok {
			t.Errorf("doctor report missing check %q", name)
			continue
		}
		if c.Status != internal.DoctorStatusOK {
			t.Errorf("expected doctor check %q to be ok, got %+v", name, c)
		}
	}
}

func makeRawTarGz(t *testing.T, writeFn func(tw *tar.Writer)) []byte {
	t.Helper()
	var buf bytes.Buffer
	gz := gzip.NewWriter(&buf)
	tw := tar.NewWriter(gz)
	writeFn(tw)
	if err := tw.Close(); err != nil {
		t.Fatal(err)
	}
	if err := gz.Close(); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

func TestUnpackRejectsPathTraversal(t *testing.T) {
	badNames := []string{
		"../escape.txt",
		"dxroot/../../escape.txt",
		"/etc/evil.txt",
	}
	for _, bad := range badNames {
		t.Run(bad, func(t *testing.T) {
			raw := makeRawTarGz(t, func(tw *tar.Writer) {
				body := []byte("owned")
				_ = tw.WriteHeader(&tar.Header{
					Name:     bad,
					Typeflag: tar.TypeReg,
					Size:     int64(len(body)),
					Mode:     0o644,
				})
				_, _ = tw.Write(body)
			})
			_, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{
				DestDir: t.TempDir(),
			})
			if err == nil {
				t.Fatalf("expected Unpack to reject path %q, but it succeeded", bad)
			}
		})
	}
}

func TestUnpackRejectsSymlinkEscape(t *testing.T) {
	cases := []struct {
		name   string
		target string
	}{
		{"dxroot/evil", "../../../etc/passwd"},
		{"dxroot/abs", "/etc/passwd"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			raw := makeRawTarGz(t, func(tw *tar.Writer) {
				_ = tw.WriteHeader(&tar.Header{
					Name:     tc.name,
					Typeflag: tar.TypeSymlink,
					Linkname: tc.target,
					Mode:     0o777,
				})
			})
			_, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{
				DestDir: t.TempDir(),
			})
			if err == nil {
				t.Fatalf("expected Unpack to reject symlink %q -> %q", tc.name, tc.target)
			}
			if !strings.Contains(err.Error(), "unsafe symlink") {
				t.Fatalf("expected unsafe symlink error, got: %v", err)
			}
		})
	}
}

func TestUnpackRejectsChecksumMismatch(t *testing.T) {
	body := []byte("tampered-contents")
	m := applepack.Manifest{
		Schema:    applepack.ManifestSchema,
		CreatedAt: "2026-01-01T00:00:00Z",
		Components: []applepack.ComponentSummary{
			{Name: "dxroot", RootPath: "dxroot", FileCount: 1, TotalBytes: int64(len(body))},
		},
		Layout: map[string]string{"dxroot": "dxroot"},
		Files: []applepack.FileEntry{
			{
				Path:      "dxroot/usr/lib/dyld",
				Component: "dxroot",
				Type:      "file",
				Size:      int64(len(body)),
				SHA256:    strings.Repeat("0", 64),
			},
		},
	}
	mBytes, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}

	raw := makeRawTarGz(t, func(tw *tar.Writer) {
		_ = tw.WriteHeader(&tar.Header{
			Name:     "dxroot/usr/lib/dyld",
			Typeflag: tar.TypeReg,
			Size:     int64(len(body)),
			Mode:     0o644,
		})
		_, _ = tw.Write(body)
		_ = tw.WriteHeader(&tar.Header{
			Name:     applepack.ManifestFilename,
			Typeflag: tar.TypeReg,
			Size:     int64(len(mBytes)),
			Mode:     0o644,
		})
		_, _ = tw.Write(mBytes)
	})

	_, err = applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{
		DestDir: t.TempDir(),
	})
	if err == nil {
		t.Fatal("expected Unpack to reject checksum mismatch")
	}
	if !strings.Contains(err.Error(), "checksum mismatch") {
		t.Fatalf("expected checksum mismatch error, got: %v", err)
	}
}

func TestPostProcessInvokesMkrootWhenPresent(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "dxroot", "System", "Library", "dyld", "dyld_shared_cache_arm64e"), "cache", 0o644)
	writeFile(t, filepath.Join(root, "simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot", "System", "Library", "Caches", "com.apple.dyld", "dyld_sim_shared_cache_arm64"), "simcache", 0o644)

	var calls []string
	res, err := applepack.PostProcess(applepack.PostProcessOptions{
		Root:       root,
		MkrootPath: "/fake/mkroot.py",
		RunCommand: func(name string, args ...string) error {
			calls = append(calls, name+" "+strings.Join(args, " "))
			return nil
		},
	})
	if err != nil {
		t.Fatalf("PostProcess failed: %v", err)
	}
	if !res.PatchedDxroot || !res.PatchedSimroot {
		t.Fatalf("expected both dxroot and simroot patched, got %+v", res)
	}
	expectedSubcmds := []string{"patch", "unpac", "prebind", "jitperm", "simpatch", "simunpac", "simjitperm"}
	if len(calls) != len(expectedSubcmds) {
		t.Fatalf("expected %d mkroot calls, got %d: %v", len(expectedSubcmds), len(calls), calls)
	}
	for i, sub := range expectedSubcmds {
		if !strings.Contains(calls[i], "/fake/mkroot.py "+sub+" ") {
			t.Errorf("call %d: expected %q, got %q", i, sub, calls[i])
		}
	}
}

func TestUnpackRejectsChainedSymlinkAndHardlinkEscape(t *testing.T) {
	t.Run("chained symlink escape", func(t *testing.T) {
		entries := []applepack.FileEntry{
			{Path: "dxroot/a/b/c/s", Component: "dxroot", Type: "symlink", LinkTarget: "../../../.."},
			{Path: "dxroot/escape", Component: "dxroot", Type: "symlink", LinkTarget: "a/b/c/s/../.bashrc"},
		}
		m := applepack.Manifest{
			Schema:    applepack.ManifestSchema,
			CreatedAt: "2026-01-01T00:00:00Z",
			Components: []applepack.ComponentSummary{
				{Name: "dxroot", RootPath: "dxroot", FileCount: len(entries), SHA256: applepack.ComputeComponentDigest(entries)},
			},
			Layout: map[string]string{"dxroot": "dxroot"},
			Files:  entries,
		}
		mBytes, err := json.Marshal(m)
		if err != nil {
			t.Fatal(err)
		}
		raw := makeRawTarGz(t, func(tw *tar.Writer) {
			_ = tw.WriteHeader(&tar.Header{Name: "dxroot/a/b/c/s", Typeflag: tar.TypeSymlink, Linkname: "../../../..", Mode: 0o777})
			_ = tw.WriteHeader(&tar.Header{Name: "dxroot/escape", Typeflag: tar.TypeSymlink, Linkname: "a/b/c/s/../.bashrc", Mode: 0o777})
			_ = tw.WriteHeader(&tar.Header{Name: applepack.ManifestFilename, Typeflag: tar.TypeReg, Size: int64(len(mBytes)), Mode: 0o644})
			_, _ = tw.Write(mBytes)
		})
		dest := t.TempDir()
		_, err = applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{DestDir: dest})
		if err == nil {
			t.Fatal("expected Unpack to reject chained symlink escape")
		}
		if !strings.Contains(err.Error(), "unsafe symlink") {
			t.Fatalf("expected unsafe symlink error, got: %v", err)
		}
		// Staging must leave DestDir untouched on failure.
		if _, statErr := os.Lstat(filepath.Join(dest, "dxroot")); !os.IsNotExist(statErr) {
			t.Fatalf("expected DestDir/dxroot not to exist after failed unpack, got err=%v", statErr)
		}
	})

	t.Run("hardlink escape", func(t *testing.T) {
		raw := makeRawTarGz(t, func(tw *tar.Writer) {
			_ = tw.WriteHeader(&tar.Header{
				Name:     "dxroot/hard",
				Typeflag: tar.TypeLink,
				Linkname: "dxroot/target",
				Mode:     0o644,
			})
		})
		_, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{DestDir: t.TempDir()})
		if err == nil {
			t.Fatal("expected Unpack to reject hardlink entry")
		}
		if !strings.Contains(err.Error(), "hardlink") {
			t.Fatalf("expected hardlink error, got: %v", err)
		}
	})
}

func TestUnpackStrictManifestRejectsExtraEntryAndEmptySHA256(t *testing.T) {
	t.Run("extra unlisted tar entry", func(t *testing.T) {
		body := []byte("hello")
		entries := []applepack.FileEntry{
			{
				Path:      "dxroot/usr/lib/dyld",
				Component: "dxroot",
				Type:      "file",
				Size:      int64(len(body)),
				SHA256:    "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
			},
		}
		m := applepack.Manifest{
			Schema:    applepack.ManifestSchema,
			CreatedAt: "2026-01-01T00:00:00Z",
			Components: []applepack.ComponentSummary{
				{Name: "dxroot", RootPath: "dxroot", FileCount: 1, TotalBytes: int64(len(body)), SHA256: applepack.ComputeComponentDigest(entries)},
			},
			Layout: map[string]string{"dxroot": "dxroot"},
			Files:  entries,
		}
		mBytes, _ := json.Marshal(m)
		raw := makeRawTarGz(t, func(tw *tar.Writer) {
			_ = tw.WriteHeader(&tar.Header{Name: "dxroot/usr/lib/dyld", Typeflag: tar.TypeReg, Size: int64(len(body)), Mode: 0o644})
			_, _ = tw.Write(body)
			extra := []byte("sneaky")
			_ = tw.WriteHeader(&tar.Header{Name: "dxroot/usr/lib/unlisted", Typeflag: tar.TypeReg, Size: int64(len(extra)), Mode: 0o644})
			_, _ = tw.Write(extra)
			_ = tw.WriteHeader(&tar.Header{Name: applepack.ManifestFilename, Typeflag: tar.TypeReg, Size: int64(len(mBytes)), Mode: 0o644})
			_, _ = tw.Write(mBytes)
		})
		_, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{DestDir: t.TempDir()})
		if err == nil {
			t.Fatal("expected Unpack to reject extra unlisted tar entry")
		}
		if !strings.Contains(err.Error(), "unlisted file") {
			t.Fatalf("expected unlisted file error, got: %v", err)
		}
	})

	t.Run("empty sha256", func(t *testing.T) {
		body := []byte("hello")
		entries := []applepack.FileEntry{
			{
				Path:      "dxroot/usr/lib/dyld",
				Component: "dxroot",
				Type:      "file",
				Size:      int64(len(body)),
				SHA256:    "",
			},
		}
		m := applepack.Manifest{
			Schema:    applepack.ManifestSchema,
			CreatedAt: "2026-01-01T00:00:00Z",
			Components: []applepack.ComponentSummary{
				{Name: "dxroot", RootPath: "dxroot", FileCount: 1, TotalBytes: int64(len(body)), SHA256: applepack.ComputeComponentDigest(entries)},
			},
			Layout: map[string]string{"dxroot": "dxroot"},
			Files:  entries,
		}
		mBytes, _ := json.Marshal(m)
		raw := makeRawTarGz(t, func(tw *tar.Writer) {
			_ = tw.WriteHeader(&tar.Header{Name: "dxroot/usr/lib/dyld", Typeflag: tar.TypeReg, Size: int64(len(body)), Mode: 0o644})
			_, _ = tw.Write(body)
			_ = tw.WriteHeader(&tar.Header{Name: applepack.ManifestFilename, Typeflag: tar.TypeReg, Size: int64(len(mBytes)), Mode: 0o644})
			_, _ = tw.Write(mBytes)
		})
		_, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{DestDir: t.TempDir()})
		if err == nil {
			t.Fatal("expected Unpack to reject empty sha256")
		}
		if !strings.Contains(err.Error(), "missing required sha256") {
			t.Fatalf("expected missing required sha256 error, got: %v", err)
		}
	})
}

func TestUnpackRewritesValidGuestAbsoluteSymlinks(t *testing.T) {
	entries := []applepack.FileEntry{
		{
			Path:       "dxroot/usr/lib/libSystem.dylib",
			Component:  "dxroot",
			Type:       "symlink",
			LinkTarget: "/usr/lib/libSystem.B.dylib",
		},
		{
			Path:       "simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot/usr/lib/libfoo.dylib",
			Component:  "simroot",
			Type:       "symlink",
			LinkTarget: "/System/Library/Frameworks/Foo.framework/Foo",
		},
	}
	m := applepack.Manifest{
		Schema:    applepack.ManifestSchema,
		CreatedAt: "2026-01-01T00:00:00Z",
		Components: []applepack.ComponentSummary{
			{Name: "dxroot", RootPath: "dxroot", FileCount: 1, SHA256: applepack.ComputeComponentDigest(entries[:1])},
			{Name: "simroot", RootPath: "simroot", FileCount: 1, SHA256: applepack.ComputeComponentDigest(entries[1:])},
		},
		Layout: map[string]string{"dxroot": "dxroot", "simroot": "simroot"},
		Files:  entries,
	}
	mBytes, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}
	raw := makeRawTarGz(t, func(tw *tar.Writer) {
		for _, e := range entries {
			_ = tw.WriteHeader(&tar.Header{
				Name:     e.Path,
				Typeflag: tar.TypeSymlink,
				Linkname: e.LinkTarget,
				Mode:     0o777,
			})
		}
		_ = tw.WriteHeader(&tar.Header{Name: applepack.ManifestFilename, Typeflag: tar.TypeReg, Size: int64(len(mBytes)), Mode: 0o644})
		_, _ = tw.Write(mBytes)
	})

	dest := t.TempDir()
	if _, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{DestDir: dest}); err != nil {
		t.Fatalf("Unpack failed for valid guest absolute symlinks: %v", err)
	}

	dxTarget, err := os.Readlink(filepath.Join(dest, "dxroot", "usr", "lib", "libSystem.dylib"))
	if err != nil {
		t.Fatalf("readlink dxroot symlink: %v", err)
	}
	if dxTarget != "libSystem.B.dylib" {
		t.Errorf("expected rewritten dxroot symlink target %q, got %q", "libSystem.B.dylib", dxTarget)
	}

	simTarget, err := os.Readlink(filepath.Join(dest, "simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot", "usr", "lib", "libfoo.dylib"))
	if err != nil {
		t.Fatalf("readlink simroot symlink: %v", err)
	}
	wantSim := "../../System/Library/Frameworks/Foo.framework/Foo"
	if simTarget != wantSim {
		t.Errorf("expected rewritten simroot symlink target %q, got %q", wantSim, simTarget)
	}
}

func TestPostProcessSkipsPatchingUnselectedComponents(t *testing.T) {
	root := t.TempDir()
	// Pre-existing dxroot and simroot caches in root.
	writeFile(t, filepath.Join(root, "dxroot", "System", "Library", "dyld", "dyld_shared_cache_arm64e"), "cache", 0o644)
	writeFile(t, filepath.Join(root, "simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot", "System", "Library", "Caches", "com.apple.dyld", "dyld_sim_shared_cache_arm64"), "simcache", 0o644)

	// Partial pull manifest containing ONLY sdks.
	sdksOnly := &applepack.Manifest{
		Schema: applepack.ManifestSchema,
		Components: []applepack.ComponentSummary{
			{Name: applepack.ComponentSDKs, RootPath: "xcode-inputs"},
		},
	}

	var calls []string
	res, err := applepack.PostProcess(applepack.PostProcessOptions{
		Root:       root,
		Manifest:   sdksOnly,
		MkrootPath: "/fake/mkroot.py",
		RunCommand: func(name string, args ...string) error {
			calls = append(calls, name+" "+strings.Join(args, " "))
			return nil
		},
	})
	if err != nil {
		t.Fatalf("PostProcess failed: %v", err)
	}
	if res.PatchedDxroot || res.PatchedSimroot {
		t.Fatalf("expected neither dxroot nor simroot to be patched for sdks-only pull, got %+v", res)
	}
	if len(calls) != 0 {
		t.Fatalf("expected 0 mkroot calls for sdks-only pull, got %v", calls)
	}
}

func TestPostProcessSurfacesMissingNumpyHint(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "dxroot", "System", "Library", "dyld", "dyld_shared_cache_arm64e"), "cache", 0o644)

	_, err := applepack.PostProcess(applepack.PostProcessOptions{
		Root:       root,
		MkrootPath: "/fake/mkroot.py",
		RunCommand: func(name string, args ...string) error {
			if len(args) >= 3 && args[2] == "unpac" {
				return errors.New("ModuleNotFoundError: No module named 'numpy'")
			}
			return nil
		},
	})
	if err == nil {
		t.Fatal("expected error when unpac fails due to missing numpy")
	}
	if !strings.Contains(err.Error(), "python3-numpy") || !strings.Contains(err.Error(), "INIX_PYDEPS") {
		t.Fatalf("expected numpy remediation hint in error, got: %v", err)
	}
}
