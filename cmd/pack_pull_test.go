package cmd

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestClassifyPullTarget(t *testing.T) {
	tmpFile := filepath.Join(t.TempDir(), "mybundle")
	if err := os.WriteFile(tmpFile, []byte("data"), 0o644); err != nil {
		t.Fatal(err)
	}

	cases := []struct {
		raw      string
		wantKind string
		wantHost string
		wantPort string
	}{
		{tmpFile, PullKindArchive, "", ""},
		{"./inix-apple-bundle.tar.gz", PullKindArchive, "", ""},
		{"/tmp/inix-apple-bundle.tgz", PullKindArchive, "", ""},
		{"../bundle.tar", PullKindArchive, "", ""},
		{"~/Downloads/bundle.tar.gz", PullKindArchive, "", ""},
		{"user@mac-host", PullKindSSH, "user@mac-host", ""},
		{"mac-mini", PullKindSSH, "mac-mini", ""},
		{"ssh://alice@mac.local:2222", PullKindSSH, "alice@mac.local", "2222"},
		{"ssh://mac.local", PullKindSSH, "mac.local", ""},
	}

	for _, tc := range cases {
		got, err := ClassifyPullTarget(tc.raw)
		if err != nil {
			t.Fatalf("ClassifyPullTarget(%q) error: %v", tc.raw, err)
		}
		if got.Kind != tc.wantKind {
			t.Errorf("ClassifyPullTarget(%q).Kind = %q, want %q", tc.raw, got.Kind, tc.wantKind)
		}
		if tc.wantKind == PullKindSSH {
			if got.SSHHost != tc.wantHost || got.SSHPort != tc.wantPort {
				t.Errorf("ClassifyPullTarget(%q) = (%q, %q), want (%q, %q)", tc.raw, got.SSHHost, got.SSHPort, tc.wantHost, tc.wantPort)
			}
		}
	}
}

func makeFixturePackOpts(t *testing.T) packCLIOptions {
	t.Helper()
	base := t.TempDir()
	xcode := filepath.Join(base, "Xcode.app")
	for _, plat := range []string{"MacOSX", "iPhoneOS", "iPhoneSimulator"} {
		p := filepath.Join(xcode, "Contents", "Developer", "Platforms", plat+".platform", "Developer", "SDKs", plat+".sdk", "SDKSettings.json")
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte("{}"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	vp := filepath.Join(xcode, "Contents", "version.plist")
	if err := os.WriteFile(vp, []byte("<plist><dict><key>CFBundleShortVersionString</key><string>27.0</string></dict></plist>"), 0o644); err != nil {
		t.Fatal(err)
	}

	sysRoot := filepath.Join(base, "sysroot")
	dyld := filepath.Join(sysRoot, "usr", "lib", "dyld")
	if err := os.MkdirAll(filepath.Dir(dyld), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(dyld, []byte("dyld"), 0o755); err != nil {
		t.Fatal(err)
	}

	simRT := filepath.Join(base, "simvol", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot")
	sv := filepath.Join(simRT, "System", "Library", "CoreServices", "SystemVersion.plist")
	if err := os.MkdirAll(filepath.Dir(sv), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(sv, []byte("<plist/>"), 0o644); err != nil {
		t.Fatal(err)
	}

	return packCLIOptions{
		Xcode:          xcode,
		SimRuntime:     filepath.Join(base, "simvol"),
		Components:     "sdks,dxroot,simroot",
		SystemRoot:     sysRoot,
		CryptexOSRoot:  filepath.Join(base, "cryptex"),
		SimVolumesRoot: filepath.Join(base, "simvols"),
	}
}

func TestRunPackDryRunAndPullArchive(t *testing.T) {
	opts := makeFixturePackOpts(t)

	// 1. Dry-run should list resolved paths without writing output file.
	dryOpts := opts
	dryOpts.DryRun = true
	dryOpts.Output = filepath.Join(t.TempDir(), "should-not-exist.tar.gz")
	var dryOut, dryErr bytes.Buffer
	if err := runPack(&dryOut, &dryErr, dryOpts); err != nil {
		t.Fatalf("runPack --dry-run failed: %v", err)
	}
	if !strings.Contains(dryOut.String(), "iNIX pack dry-run") || !strings.Contains(dryOut.String(), "xcode-inputs/meta/version.plist") {
		t.Fatalf("unexpected dry-run output:\n%s", dryOut.String())
	}
	if _, err := os.Stat(dryOpts.Output); !os.IsNotExist(err) {
		t.Fatalf("dry-run should not create output file %s", dryOpts.Output)
	}

	// 2. Real pack to file.
	bundlePath := filepath.Join(t.TempDir(), "inix-apple-bundle.tar.gz")
	opts.Output = bundlePath
	var packOut, packErr bytes.Buffer
	if err := runPack(&packOut, &packErr, opts); err != nil {
		t.Fatalf("runPack failed: %v", err)
	}
	if _, err := os.Stat(bundlePath); err != nil {
		t.Fatalf("expected archive %s to exist: %v", bundlePath, err)
	}

	// 3. Pull from local archive into fresh root with doctor enabled on a simulated Docker host.
	fakeBinDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(fakeBinDir, "docker"), []byte("#!/bin/sh\nexit 0\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", fakeBinDir)
	t.Setenv("INIX_IN_CONTAINER", "")

	destRoot := t.TempDir()
	var pullOut, pullErr bytes.Buffer
	err := runPull(&pullOut, &pullErr, pullCLIOptions{
		Target:    bundlePath,
		Root:      destRoot,
		SkipPatch: true,
		NoDoctor:  false,
	})
	if err != nil {
		t.Fatalf("runPull archive failed: %v", err)
	}
	outText := pullOut.String()
	for _, want := range []string{"Pulled sdks, dxroot, simroot", "env.sh", "MacOSX.sdk", "DXROOT", "SIMROOT", "Status: READY (container mode)"} {
		if !strings.Contains(outText, want) {
			t.Errorf("pull output missing %q:\n%s", want, outText)
		}
	}
}

func TestRunPullSSHStreamingAndMissingInixError(t *testing.T) {
	opts := makeFixturePackOpts(t)
	bundlePath := filepath.Join(t.TempDir(), "stream.tar.gz")
	opts.Output = bundlePath
	var packOut, packErr bytes.Buffer
	if err := runPack(&packOut, &packErr, opts); err != nil {
		t.Fatalf("runPack failed: %v", err)
	}

	// Fake ssh binary that streams the bundle archive to stdout.
	fakeSSH := filepath.Join(t.TempDir(), "fake-ssh.sh")
	script := "#!/bin/sh\ncat '" + bundlePath + "'\n"
	if err := os.WriteFile(fakeSSH, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}

	destRoot := t.TempDir()
	var pullOut, pullErr bytes.Buffer
	err := runPull(&pullOut, &pullErr, pullCLIOptions{
		Target:    "alice@mac-host",
		Root:      destRoot,
		SkipPatch: true,
		NoDoctor:  true,
		SSHBinary: fakeSSH,
	})
	if err != nil {
		t.Fatalf("runPull SSH streaming failed: %v", err)
	}
	if _, err := os.Stat(filepath.Join(destRoot, "env.sh")); err != nil {
		t.Fatalf("expected env.sh after SSH pull: %v", err)
	}

	// Fake ssh binary simulating missing `inix` on the remote Mac (exit 127).
	missingSSH := filepath.Join(t.TempDir(), "missing-inix-ssh.sh")
	missingScript := "#!/bin/sh\necho 'inix: not installed on remote Mac' >&2\nexit 127\n"
	if err := os.WriteFile(missingSSH, []byte(missingScript), 0o755); err != nil {
		t.Fatal(err)
	}

	var missOut, missErr bytes.Buffer
	err = runPull(&missOut, &missErr, pullCLIOptions{
		Target:    "alice@mac-host",
		Root:      t.TempDir(),
		SkipPatch: true,
		NoDoctor:  true,
		SSHBinary: missingSSH,
	})
	if err == nil {
		t.Fatal("expected error when remote Mac lacks inix")
	}
	if !strings.Contains(err.Error(), "curl -fsSL https://github.com/DynacomSolutions/iNIX/releases/latest/download/install.sh | sh") {
		t.Fatalf("expected install hint in error, got: %v", err)
	}
}

func TestClassifyAndRunPullRejectsSSHOptionInjectionAndBadPort(t *testing.T) {
	badTargets := []string{
		"-oProxyCommand=id",
		"ssh://-oProxyCommand=id:22",
		"ssh://alice@-badhost:22",
		"alice@-badhost",
		"host with space",
		"ssh://alice@mac.local:99999",
		"ssh://alice@mac.local:0",
	}
	for _, raw := range badTargets {
		t.Run(raw, func(t *testing.T) {
			if _, err := ClassifyPullTarget(raw); err == nil {
				t.Fatalf("expected ClassifyPullTarget(%q) to fail", raw)
			}
		})
	}

	badPorts := []string{"0", "65536", "-22", "22;id", "abc"}
	for _, port := range badPorts {
		t.Run("port_"+port, func(t *testing.T) {
			var out, errBuf bytes.Buffer
			err := runPull(&out, &errBuf, pullCLIOptions{
				Target:    "alice@mac-host",
				SSHPort:   port,
				Root:      t.TempDir(),
				SkipPatch: true,
				NoDoctor:  true,
			})
			if err == nil {
				t.Fatalf("expected runPull with invalid port %q to fail", port)
			}
		})
	}
}

func TestRunPullArchiveRejectsXcodeAndFiltersComponents(t *testing.T) {
	opts := makeFixturePackOpts(t)
	bundlePath := filepath.Join(t.TempDir(), "bundle.tar.gz")
	opts.Output = bundlePath
	var packOut, packErr bytes.Buffer
	if err := runPack(&packOut, &packErr, opts); err != nil {
		t.Fatalf("runPack failed: %v", err)
	}

	// --xcode must be rejected when pulling from a local archive.
	var out, errBuf bytes.Buffer
	err := runPull(&out, &errBuf, pullCLIOptions{
		Target:    bundlePath,
		Root:      t.TempDir(),
		Xcode:     "/Applications/Xcode.app",
		SkipPatch: true,
		NoDoctor:  true,
	})
	if err == nil || !strings.Contains(err.Error(), "--xcode") {
		t.Fatalf("expected --xcode usage error on local archive, got: %v", err)
	}

	// --components sdks must unpack only xcode-inputs, not dxroot or simroot.
	destRoot := t.TempDir()
	out.Reset()
	errBuf.Reset()
	err = runPull(&out, &errBuf, pullCLIOptions{
		Target:     bundlePath,
		Root:       destRoot,
		Components: "sdks",
		SkipPatch:  true,
		NoDoctor:   true,
	})
	if err != nil {
		t.Fatalf("runPull archive --components sdks failed: %v", err)
	}
	if _, err := os.Stat(filepath.Join(destRoot, "xcode-inputs")); err != nil {
		t.Fatalf("expected xcode-inputs to exist: %v", err)
	}
	if _, err := os.Stat(filepath.Join(destRoot, "dxroot")); !os.IsNotExist(err) {
		t.Fatalf("expected dxroot not to be unpacked when --components sdks is set, err=%v", err)
	}
	if _, err := os.Stat(filepath.Join(destRoot, "simroot")); !os.IsNotExist(err) {
		t.Fatalf("expected simroot not to be unpacked when --components sdks is set, err=%v", err)
	}
}

func TestPullUsesTheSameRootAsRunAndDoctor(t *testing.T) {
	opts := makeFixturePackOpts(t)
	opts.Output = filepath.Join(t.TempDir(), "bundle.tar.gz")
	var sink bytes.Buffer
	if err := runPack(&sink, &sink, opts); err != nil {
		t.Fatal(err)
	}
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("INIX_ROOT", "")
	t.Setenv("INIX_LOCAL_ROOT", "")
	for _, tc := range []struct{ key, value, want string }{
		{"INIX_HOME", "~/from-home-variable", filepath.Join(home, "from-home-variable")},
		{"INIX_ROOT", "~/from-root-variable", filepath.Join(home, "from-root-variable")},
	} {
		t.Setenv(tc.key, tc.value)
		if err := runPull(&sink, &sink, pullCLIOptions{Target: opts.Output, SkipPatch: true, NoDoctor: true}); err != nil {
			t.Fatal(err)
		}
		if _, err := os.Stat(filepath.Join(tc.want, "env.sh")); err != nil {
			t.Errorf("%s=%s: %v", tc.key, tc.value, err)
		}
	}
}

func TestPullOverSSHInstallsOnlyTheRequestedComponents(t *testing.T) {
	opts := makeFixturePackOpts(t)
	opts.Output = filepath.Join(t.TempDir(), "bundle.tar.gz")
	var sink bytes.Buffer
	if err := runPack(&sink, &sink, opts); err != nil {
		t.Fatal(err)
	}
	// The remote side sends every component, whatever was asked.
	ssh := filepath.Join(t.TempDir(), "ssh.sh")
	if err := os.WriteFile(ssh, []byte("#!/bin/sh\ncat '"+opts.Output+"'\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	if err := runPull(&sink, &sink, pullCLIOptions{Target: "mac", Root: root, Components: "sdks", NoDoctor: true, SSHBinary: ssh}); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(root, "xcode-inputs")); err != nil {
		t.Error(err)
	}
	if _, err := os.Stat(filepath.Join(root, "dxroot")); !os.IsNotExist(err) {
		t.Errorf("dxroot was installed although only sdks was requested (err=%v)", err)
	}
}

func TestPullReportsMissingPatchToolsBeforeTheTransfer(t *testing.T) {
	marker := filepath.Join(t.TempDir(), "ssh-ran")
	ssh := filepath.Join(t.TempDir(), "ssh.sh")
	if err := os.WriteFile(ssh, []byte("#!/bin/sh\n: > '"+marker+"'\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", t.TempDir())
	var sink bytes.Buffer
	err := runPull(&sink, &sink, pullCLIOptions{Target: "mac", Root: t.TempDir(), NoDoctor: true, SSHBinary: ssh})
	if err == nil || !strings.Contains(err.Error(), "--skip-patch") {
		t.Fatalf("expected an error that names --skip-patch, got %v", err)
	}
	if _, statErr := os.Stat(marker); !os.IsNotExist(statErr) {
		t.Fatal("ssh ran before the tool check")
	}
}
