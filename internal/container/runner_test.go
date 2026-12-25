package container

import (
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func mapGetenv(m map[string]string) func(string) string {
	return func(k string) string { return m[k] }
}

func fakeLookPath(bins map[string]string) func(string) (string, error) {
	return func(name string) (string, error) {
		if p, ok := bins[name]; ok {
			return p, nil
		}
		return "", errors.New("not found")
	}
}

func TestDefaultImage(t *testing.T) {
	cases := []struct {
		version string
		want    string
	}{
		{"0.5.0", "ghcr.io/dynacomsolutions/inix:0.5.0"},
		{"v0.5.0", "ghcr.io/dynacomsolutions/inix:0.5.0"},
		{"0.5.0+build.1", "ghcr.io/dynacomsolutions/inix:0.5.0"},
		{"  v1.2.3-rc.1  ", "ghcr.io/dynacomsolutions/inix:1.2.3-rc.1"},
		{"dev", "ghcr.io/dynacomsolutions/inix:latest"},
		{"dev-abc123", "ghcr.io/dynacomsolutions/inix:latest"},
		{"unknown", "ghcr.io/dynacomsolutions/inix:latest"},
		{"", "ghcr.io/dynacomsolutions/inix:latest"},
		{"v", "ghcr.io/dynacomsolutions/inix:latest"},
	}
	for _, tc := range cases {
		if got := DefaultImage(tc.version); got != tc.want {
			t.Errorf("DefaultImage(%q) = %q, want %q", tc.version, got, tc.want)
		}
	}
}

func TestDetectRuntime(t *testing.T) {
	// Prefers docker over podman on auto-detect.
	name, path, err := DetectRuntime("", mapGetenv(nil), fakeLookPath(map[string]string{
		"docker": "/usr/bin/docker",
		"podman": "/usr/bin/podman",
	}))
	if err != nil || name != "docker" || path != "/usr/bin/docker" {
		t.Fatalf("auto-detect docker: got (%q, %q, %v)", name, path, err)
	}

	// Falls back to podman when docker is absent.
	name, path, err = DetectRuntime("", mapGetenv(nil), fakeLookPath(map[string]string{
		"podman": "/usr/bin/podman",
	}))
	if err != nil || name != "podman" || path != "/usr/bin/podman" {
		t.Fatalf("auto-detect podman: got (%q, %q, %v)", name, path, err)
	}

	// Respects INIX_CONTAINER_RUNTIME env var.
	name, path, err = DetectRuntime("", mapGetenv(map[string]string{"INIX_CONTAINER_RUNTIME": "podman"}), fakeLookPath(map[string]string{
		"docker": "/usr/bin/docker",
		"podman": "/usr/bin/podman",
	}))
	if err != nil || name != "podman" || path != "/usr/bin/podman" {
		t.Fatalf("env podman: got (%q, %q, %v)", name, path, err)
	}

	// Explicit flag overrides env var.
	name, path, err = DetectRuntime("docker", mapGetenv(map[string]string{"INIX_CONTAINER_RUNTIME": "podman"}), fakeLookPath(map[string]string{
		"docker": "/usr/bin/docker",
		"podman": "/usr/bin/podman",
	}))
	if err != nil || name != "docker" || path != "/usr/bin/docker" {
		t.Fatalf("explicit docker: got (%q, %q, %v)", name, path, err)
	}

	// Rejects unknown runtime with UsageError.
	_, _, err = DetectRuntime("nerdctl", mapGetenv(nil), fakeLookPath(nil))
	if err == nil || !IsUsageError(err) {
		t.Fatalf("expected UsageError for unknown runtime, got %v", err)
	}

	// Missing runtime returns actionable error.
	_, _, err = DetectRuntime("", mapGetenv(nil), fakeLookPath(nil))
	if err == nil || !strings.Contains(err.Error(), "Docker or Podman") {
		t.Fatalf("expected missing runtime error, got %v", err)
	}
}

func TestResolveRoot(t *testing.T) {
	if got := ResolveRoot("/explicit", mapGetenv(map[string]string{"INIX_ROOT": "/env", "HOME": "/u"})); got != "/explicit" {
		t.Errorf("explicit: got %q", got)
	}
	if got := ResolveRoot("", mapGetenv(map[string]string{"INIX_ROOT": "/inix-env", "INIX_LOCAL_ROOT": "/local", "HOME": "/u"})); got != "/inix-env" {
		t.Errorf("INIX_ROOT: got %q", got)
	}
	if got := ResolveRoot("", mapGetenv(map[string]string{"INIX_LOCAL_ROOT": "/local", "HOME": "/u"})); got != "/local" {
		t.Errorf("INIX_LOCAL_ROOT: got %q", got)
	}
	if got := ResolveRoot("", mapGetenv(map[string]string{"HOME": "/u"})); got != filepath.Join("/u", ".inix") {
		t.Errorf("HOME default: got %q", got)
	}
	if got := ResolveRoot("~/custom-inix", mapGetenv(map[string]string{"HOME": "/u"})); got != filepath.Join("/u", "custom-inix") {
		t.Errorf("tilde expansion: got %q", got)
	}
}

func TestBuildCommandArgvAndOptionalActool(t *testing.T) {
	rootDir := t.TempDir()
	workDir := t.TempDir()
	actoolPath := filepath.Join(t.TempDir(), "viraptor-actool")
	if err := os.WriteFile(actoolPath, []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}

	spec, err := BuildCommand(RunOptions{
		GOOS:        "darwin", // no user mapping: TestUserMapping covers it
		Version:     "v0.5.0",
		Root:        rootDir,
		Workdir:     workDir,
		Pull:        "missing",
		Interactive: true,
		TTY:         false,
		Command:     []string{"inix-xcodebuild", "-project", "App.xcodeproj", "-scheme", "App"},
		Getenv: mapGetenv(map[string]string{
			"INIX_VIRAPTOR_ACTOOL": actoolPath,
		}),
		LookPath: fakeLookPath(map[string]string{"docker": "/usr/bin/docker"}),
	})
	if err != nil {
		t.Fatalf("BuildCommand failed: %v", err)
	}

	wantArgs := []string{
		"run", "--rm",
		"-i",
		"--pull=missing",
		"-v", workDir + ":/workspace",
		"-w", "/workspace",
		"-v", rootDir + ":/inix-root:ro",
		"-v", actoolPath + ":/inix-tools/viraptor-actool:ro",
		"-e", "INIX_VIRAPTOR_ACTOOL=/inix-tools/viraptor-actool",
		"-e", "INIX_ROOT=/inix-root",
		"-e", "INIX_LOCAL_ROOT=/inix-root",
		"-e", "INIX_IN_CONTAINER=1",
		"ghcr.io/dynacomsolutions/inix:0.5.0",
		"/bin/sh", "-c", `mkdir -p "$HOME" 2>/dev/null; if [ -f /inix-root/env.sh ]; then . /inix-root/env.sh; fi; exec "$@"`, "inix-run",
		"inix-xcodebuild", "-project", "App.xcodeproj", "-scheme", "App",
	}
	if !reflect.DeepEqual(spec.Args, wantArgs) {
		t.Fatalf("BuildCommand args mismatch:\ngot:  %#v\nwant: %#v", spec.Args, wantArgs)
	}

	// Verify TTY adds -t and non-existent INIX_VIRAPTOR_ACTOOL is skipped.
	specTTY, err := BuildCommand(RunOptions{
		Version:     "dev",
		Root:        rootDir,
		Workdir:     workDir,
		Interactive: true,
		TTY:         true,
		Command:     []string{"inix", "doctor"},
		Getenv: mapGetenv(map[string]string{
			"INIX_VIRAPTOR_ACTOOL": "/does/not/exist/actool",
			"INIX_IMAGE":           "custom.registry/inix:test",
		}),
		LookPath: fakeLookPath(map[string]string{"podman": "/usr/bin/podman"}),
	})
	if err != nil {
		t.Fatalf("BuildCommand TTY failed: %v", err)
	}
	if specTTY.RuntimeName != "podman" || specTTY.Image != "custom.registry/inix:test" {
		t.Fatalf("unexpected specTTY: %+v", specTTY)
	}
	joined := strings.Join(specTTY.Args, " ")
	if !strings.Contains(joined, " -i -t ") {
		t.Errorf("expected -i -t when TTY=true, got %q", joined)
	}
	if strings.Contains(joined, "INIX_VIRAPTOR_ACTOOL") {
		t.Errorf("non-existent INIX_VIRAPTOR_ACTOOL must not be mounted, got %q", joined)
	}
}

func TestBuildCommandErrors(t *testing.T) {
	workDir := t.TempDir()
	missingRoot := filepath.Join(t.TempDir(), "missing-inix")

	// Missing root gives actionable inix pull hint.
	_, err := BuildCommand(RunOptions{
		Root:     missingRoot,
		Workdir:  workDir,
		Command:  []string{"echo", "hi"},
		Getenv:   mapGetenv(nil),
		LookPath: fakeLookPath(map[string]string{"docker": "/usr/bin/docker"}),
	})
	if err == nil || !strings.Contains(err.Error(), "inix pull") {
		t.Fatalf("expected missing root error with 'inix pull' hint, got: %v", err)
	}

	// Invalid --pull policy gives UsageError.
	_, err = BuildCommand(RunOptions{
		Root:     workDir,
		Workdir:  workDir,
		Pull:     "sometimes",
		Command:  []string{"echo", "hi"},
		Getenv:   mapGetenv(nil),
		LookPath: fakeLookPath(map[string]string{"docker": "/usr/bin/docker"}),
	})
	if err == nil || !IsUsageError(err) {
		t.Fatalf("expected UsageError for invalid --pull, got: %v", err)
	}

	// Empty command gives UsageError.
	_, err = BuildCommand(RunOptions{
		Root:     workDir,
		Workdir:  workDir,
		Getenv:   mapGetenv(nil),
		LookPath: fakeLookPath(map[string]string{"docker": "/usr/bin/docker"}),
	})
	if err == nil || !IsUsageError(err) {
		t.Fatalf("expected UsageError for empty command, got: %v", err)
	}

	// Host path containing ':' is rejected before constructing -v mount specs.
	colonDir := filepath.Join(t.TempDir(), "bad:dir")
	if err := os.MkdirAll(colonDir, 0o755); err != nil {
		t.Fatal(err)
	}
	_, err = BuildCommand(RunOptions{
		Root:     workDir,
		Workdir:  colonDir,
		Command:  []string{"echo", "hi"},
		Getenv:   mapGetenv(nil),
		LookPath: fakeLookPath(map[string]string{"docker": "/usr/bin/docker"}),
	})
	if err == nil || !strings.Contains(err.Error(), "cannot be bind-mounted") || !strings.Contains(err.Error(), "':'") {
		t.Fatalf("expected clear bind-mount error for path with ':', got: %v", err)
	}
}

func TestFormatShellCommand(t *testing.T) {
	got := FormatShellCommand("docker", []string{"run", "--rm", "-c", `mkdir -p "$HOME" 2>/dev/null; if [ -f /inix-root/env.sh ]; then . /inix-root/env.sh; fi; exec "$@"`})
	if !strings.HasPrefix(got, "docker run --rm -c '") {
		t.Fatalf("unexpected formatted shell command: %s", got)
	}
}

func TestUserMapping(t *testing.T) {
	id := func(n int) func() int { return func() int { return n } }
	for _, tc := range []struct {
		name, goos, runtime, security string
		uid                           int
		want                          []string
	}{
		{"docker with a root daemon", "linux", "docker", `["name=seccomp,profile=builtin"]`, 1000, []string{"--user", "1000:100", "-e", "HOME=" + containerHome}},
		{"rootless docker", "linux", "docker", `["name=seccomp,profile=builtin","name=rootless"]`, 1000, nil},
		{"rootless podman", "linux", "podman", "", 1000, []string{"--userns=keep-id", "-e", "HOME=" + containerHome}},
		{"root on the host", "linux", "docker", "", 0, nil},
		{"macOS", "darwin", "docker", "", 501, nil},
	} {
		got := userArgs(RunOptions{GOOS: tc.goos, UID: id(tc.uid), GID: id(100), Output: func(string, ...string) ([]byte, error) { return []byte(tc.security), nil }}, tc.runtime, "/bin/"+tc.runtime)
		if !reflect.DeepEqual(got, tc.want) {
			t.Errorf("%s: got %q, want %q", tc.name, got, tc.want)
		}
	}
}

// podman-docker installs Podman as docker: it has no .SecurityOptions, so that query fails.
func TestUserMappingOfPodmanNamedDocker(t *testing.T) {
	id := func() int { return 1000 }
	for rootless, want := range map[string][]string{
		"true\n":  {"--userns=keep-id", "-e", "HOME=" + containerHome},
		"false\n": {"--user", "1000:1000", "-e", "HOME=" + containerHome},
	} {
		output := func(_ string, args ...string) ([]byte, error) {
			if strings.Contains(strings.Join(args, " "), "SecurityOptions") {
				return nil, errors.New("can't evaluate field SecurityOptions")
			}
			return []byte(rootless), nil
		}
		if got := userArgs(RunOptions{GOOS: "linux", UID: id, GID: id, Output: output}, "docker", "/bin/docker"); !reflect.DeepEqual(got, want) {
			t.Errorf("rootless %q: got %q, want %q", rootless, got, want)
		}
	}
}
