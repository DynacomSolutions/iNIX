package container

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
)

const (
	DefaultImageRepo            = "ghcr.io/dynacomsolutions/inix"
	ContainerWorkspacePath      = "/workspace"
	ContainerRootPath           = "/inix-root"
	ContainerViraptorActoolPath = "/inix-tools/viraptor-actool"

	// containerHome is a writable HOME for a user that the image does not know.
	containerHome        = "/tmp/inix-home"
	containerEntryScript = `mkdir -p "$HOME" 2>/dev/null; if [ -f /inix-root/env.sh ]; then . /inix-root/env.sh; fi; exec "$@"`
)

// UsageError marks invalid CLI flags or arguments so callers can return exit code 2.
type UsageError struct {
	Err error
}

func (e *UsageError) Error() string { return e.Err.Error() }
func (e *UsageError) Unwrap() error { return e.Err }

// IsUsageError reports whether err is a UsageError.
func IsUsageError(err error) bool {
	var ue *UsageError
	return errors.As(err, &ue)
}

// RunOptions configures a container invocation for `inix run`.
type RunOptions struct {
	Image       string
	Version     string
	Runtime     string
	Root        string
	Workdir     string
	Pull        string
	DryRun      bool
	Command     []string
	Interactive bool
	TTY         bool

	// Optional dependency overrides for testing.
	Getenv   func(string) string
	LookPath func(string) (string, error)
	Getwd    func() (string, error)
	Stat     func(string) (os.FileInfo, error)
	Output   func(name string, args ...string) ([]byte, error)
	GOOS     string
	UID, GID func() int
}

// CommandSpec is the resolved container runtime invocation.
type CommandSpec struct {
	RuntimeName string
	RuntimePath string
	Image       string
	Root        string
	Workdir     string
	Args        []string
}

// DefaultImage derives the default GHCR image reference from the CLI build version.
// Examples: "0.5.0" -> ":0.5.0", "v0.5.0" -> ":0.5.0", "dev" -> ":latest".
func DefaultImage(version string) string {
	v := strings.TrimSpace(version)
	if v == "" || v == "dev" || v == "unknown" || strings.HasPrefix(v, "dev-") || strings.ContainsAny(v, " \t\r\n") {
		return DefaultImageRepo + ":latest"
	}
	tag := strings.TrimPrefix(v, "v")
	if idx := strings.IndexByte(tag, '+'); idx >= 0 {
		tag = tag[:idx]
	}
	if tag == "" || tag == "dev" {
		tag = "latest"
	}
	return DefaultImageRepo + ":" + tag
}

// ValidatePullPolicy checks whether policy is empty or one of always, missing, never.
func ValidatePullPolicy(policy string) (string, error) {
	p := strings.ToLower(strings.TrimSpace(policy))
	switch p {
	case "", "always", "missing", "never":
		return p, nil
	default:
		return "", &UsageError{Err: fmt.Errorf("invalid --pull policy %q (expected one of: always, missing, never)", policy)}
	}
}

// DetectRuntime resolves the container runtime (docker or podman).
// Priority: explicit flag -> INIX_CONTAINER_RUNTIME env var -> auto-detect docker then podman on PATH.
func DetectRuntime(explicit string, getenv func(string) string, lookPath func(string) (string, error)) (string, string, error) {
	if getenv == nil {
		getenv = os.Getenv
	}
	if lookPath == nil {
		lookPath = exec.LookPath
	}

	chosen := strings.TrimSpace(explicit)
	if chosen == "" {
		chosen = strings.TrimSpace(getenv("INIX_CONTAINER_RUNTIME"))
	}
	if chosen != "" {
		norm := strings.ToLower(chosen)
		if norm != "docker" && norm != "podman" {
			return "", "", &UsageError{Err: fmt.Errorf("unsupported container runtime %q (expected docker or podman)", chosen)}
		}
		p, err := lookPath(norm)
		if err != nil || p == "" {
			return "", "", fmt.Errorf("container runtime %q not found on PATH; install Docker or Podman", norm)
		}
		return norm, p, nil
	}

	for _, candidate := range []string{"docker", "podman"} {
		if p, err := lookPath(candidate); err == nil && p != "" {
			return candidate, p, nil
		}
	}
	return "", "", fmt.Errorf("no container runtime found on PATH (checked docker, podman); install Docker or Podman to use 'inix run'")
}

// ResolveRoot resolves the host iNIX root directory.
// Priority: explicit flag -> INIX_ROOT -> INIX_LOCAL_ROOT -> INIX_HOME -> $HOME/.inix.
func ResolveRoot(explicit string, getenv func(string) string) string {
	if getenv == nil {
		getenv = os.Getenv
	}
	if v := strings.TrimSpace(explicit); v != "" {
		return ExpandTilde(v, getenv)
	}
	for _, key := range []string{"INIX_ROOT", "INIX_LOCAL_ROOT", "INIX_HOME"} {
		if v := strings.TrimSpace(getenv(key)); v != "" {
			return ExpandTilde(v, getenv)
		}
	}
	if h := strings.TrimSpace(getenv("HOME")); h != "" {
		return filepath.Join(h, ".inix")
	}
	if h, err := os.UserHomeDir(); err == nil && h != "" {
		return filepath.Join(h, ".inix")
	}
	return ".inix"
}

// ExpandTilde replaces a leading ~ with the home directory. A nil getenv reads the process environment.
func ExpandTilde(p string, getenv func(string) string) string {
	if p == "~" {
		if h := homeDir(getenv); h != "" {
			return h
		}
		return p
	}
	if strings.HasPrefix(p, "~/") {
		if h := homeDir(getenv); h != "" {
			return filepath.Join(h, p[2:])
		}
	}
	return p
}

func homeDir(getenv func(string) string) string {
	if getenv == nil {
		getenv = os.Getenv
	}
	if h := strings.TrimSpace(getenv("HOME")); h != "" {
		return h
	}
	if h, err := os.UserHomeDir(); err == nil {
		return h
	}
	return ""
}

// BuildCommand validates options and constructs the container runtime command specification.
func BuildCommand(opts RunOptions) (CommandSpec, error) {
	if len(opts.Command) == 0 {
		return CommandSpec{}, &UsageError{Err: fmt.Errorf("a command to run inside the container is required (e.g. 'inix run -- inix-xcodebuild ...')")}
	}

	getenv := opts.Getenv
	if getenv == nil {
		getenv = os.Getenv
	}
	lookPath := opts.LookPath
	if lookPath == nil {
		lookPath = exec.LookPath
	}
	getwd := opts.Getwd
	if getwd == nil {
		getwd = os.Getwd
	}
	statFn := opts.Stat
	if statFn == nil {
		statFn = os.Stat
	}

	pullPolicy, err := ValidatePullPolicy(opts.Pull)
	if err != nil {
		return CommandSpec{}, err
	}

	runtimeName, runtimePath, err := DetectRuntime(opts.Runtime, getenv, lookPath)
	if err != nil {
		return CommandSpec{}, err
	}

	rawRoot := ResolveRoot(opts.Root, getenv)
	absRoot, err := filepath.Abs(rawRoot)
	if err != nil {
		return CommandSpec{}, fmt.Errorf("resolve --root %q: %w", rawRoot, err)
	}
	rootInfo, err := statFn(absRoot)
	if err != nil || !rootInfo.IsDir() {
		return CommandSpec{}, fmt.Errorf("iNIX root %q does not exist; run 'inix pull <user@host>' or 'inix pull <archive>' first", absRoot)
	}

	rawWorkdir := strings.TrimSpace(opts.Workdir)
	if rawWorkdir == "" {
		rawWorkdir, err = getwd()
		if err != nil {
			return CommandSpec{}, fmt.Errorf("resolve working directory: %w", err)
		}
	} else {
		rawWorkdir = ExpandTilde(rawWorkdir, getenv)
	}
	absWorkdir, err := filepath.Abs(rawWorkdir)
	if err != nil {
		return CommandSpec{}, fmt.Errorf("resolve --workdir %q: %w", rawWorkdir, err)
	}
	wdInfo, err := statFn(absWorkdir)
	if err != nil || !wdInfo.IsDir() {
		return CommandSpec{}, fmt.Errorf("working directory %q does not exist or is not a directory", absWorkdir)
	}

	image := strings.TrimSpace(opts.Image)
	if image == "" {
		image = strings.TrimSpace(getenv("INIX_IMAGE"))
	}
	if image == "" {
		image = DefaultImage(opts.Version)
	}

	args := []string{"run", "--rm"}
	if opts.Interactive {
		args = append(args, "-i")
	}
	if opts.TTY {
		args = append(args, "-t")
	}
	if pullPolicy != "" {
		args = append(args, "--pull="+pullPolicy)
	}

	args = append(args, userArgs(opts, runtimeName, runtimePath)...)

	if err := validateBindMountPath("--workdir", absWorkdir); err != nil {
		return CommandSpec{}, err
	}
	if err := validateBindMountPath("--root", absRoot); err != nil {
		return CommandSpec{}, err
	}

	args = append(args,
		"-v", absWorkdir+":"+ContainerWorkspacePath,
		"-w", ContainerWorkspacePath,
		"-v", absRoot+":"+ContainerRootPath+":ro",
	)

	if actool := strings.TrimSpace(getenv("INIX_VIRAPTOR_ACTOOL")); actool != "" {
		actool = ExpandTilde(actool, getenv)
		if absActool, err := filepath.Abs(actool); err == nil {
			if info, err := statFn(absActool); err == nil && !info.IsDir() {
				if err := validateBindMountPath("INIX_VIRAPTOR_ACTOOL", absActool); err != nil {
					return CommandSpec{}, err
				}
				args = append(args,
					"-v", absActool+":"+ContainerViraptorActoolPath+":ro",
					"-e", "INIX_VIRAPTOR_ACTOOL="+ContainerViraptorActoolPath,
				)
			}
		}
	}

	args = append(args,
		"-e", "INIX_ROOT="+ContainerRootPath,
		"-e", "INIX_LOCAL_ROOT="+ContainerRootPath,
		"-e", "INIX_IN_CONTAINER=1",
		image,
		"/bin/sh", "-c", containerEntryScript, "inix-run",
	)
	args = append(args, opts.Command...)

	return CommandSpec{
		RuntimeName: runtimeName,
		RuntimePath: runtimePath,
		Image:       image,
		Root:        absRoot,
		Workdir:     absWorkdir,
		Args:        args,
	}, nil
}

// userArgs maps the container user to the user of the host, so files that a build writes to the
// workspace belong to that user and not to root.
//
//   - macOS: the virtual machine of the runtime maps the owner itself.
//   - Rootless Podman: root in the container is the host user. keep-id gives that user its own id.
//   - Rootless Docker: root in the container is the host user, and Docker has no keep-id.
//   - Docker with a root daemon: ids are the same on both sides, so the id of the host user is set.
func userArgs(opts RunOptions, runtimeName, runtimePath string) []string {
	goos, uid, gid := opts.GOOS, opts.UID, opts.GID
	if goos == "" {
		goos = runtime.GOOS
	}
	if uid == nil {
		uid = os.Getuid
	}
	if gid == nil {
		gid = os.Getgid
	}
	if goos != "linux" || uid() == 0 {
		return nil
	}
	home := []string{"-e", "HOME=" + containerHome}
	if runtimeName == "podman" {
		return append([]string{"--userns=keep-id"}, home...)
	}
	output := opts.Output
	if output == nil {
		output = func(name string, args ...string) ([]byte, error) { return exec.Command(name, args...).Output() }
	}
	out, err := output(runtimePath, "info", "--format", "{{json .SecurityOptions}}")
	if err == nil && strings.Contains(string(out), "rootless") {
		return nil
	}
	if err != nil {
		// The docker command can be Podman (podman-docker), which has no .SecurityOptions.
		out, err = output(runtimePath, "info", "--format", "{{.Host.Security.Rootless}}")
		if err == nil && strings.TrimSpace(string(out)) == "true" {
			return append([]string{"--userns=keep-id"}, home...)
		}
	}
	return append([]string{"--user", fmt.Sprintf("%d:%d", uid(), gid())}, home...)
}

func validateBindMountPath(label, p string) error {
	if strings.ContainsAny(p, ":\n\r") {
		return fmt.Errorf("%s path %q cannot be bind-mounted because it contains ':' or a newline; rename or move the directory and retry", label, p)
	}
	return nil
}

// IsTerminal reports whether f is connected to a character device (TTY).
func IsTerminal(f *os.File) bool {
	if f == nil {
		return false
	}
	fi, err := f.Stat()
	if err != nil {
		return false
	}
	return (fi.Mode() & os.ModeCharDevice) != 0
}

// FormatShellCommand renders a command and its arguments as a shell-safe line.
func FormatShellCommand(binary string, args []string) string {
	parts := make([]string, 0, len(args)+1)
	parts = append(parts, shellQuote(binary))
	for _, a := range args {
		parts = append(parts, shellQuote(a))
	}
	return strings.Join(parts, " ")
}

func shellQuote(s string) string {
	if s == "" {
		return "''"
	}
	safe := true
	for i := 0; i < len(s); i++ {
		c := s[i]
		if !((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
			c == '_' || c == '-' || c == '.' || c == '/' || c == ':' || c == '=' || c == '+' || c == '@') {
			safe = false
			break
		}
	}
	if safe {
		return s
	}
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}
