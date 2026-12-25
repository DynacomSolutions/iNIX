package applepack

import (
	"bytes"
	"context"
	"fmt"
	"inix/inix/scripts"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

// globalPreferencesPlistBytes is the exact Apple binary plist for
// {"AppleShowScrollBars": "Always"} (matching scripts/darwinuser/fetchroot.sh:24-28).
var globalPreferencesPlistBytes = []byte{
	0x62, 0x70, 0x6c, 0x69, 0x73, 0x74, 0x30, 0x30, 0xd1, 0x01, 0x02, 0x5f, 0x10, 0x13, 0x41, 0x70,
	0x70, 0x6c, 0x65, 0x53, 0x68, 0x6f, 0x77, 0x53, 0x63, 0x72, 0x6f, 0x6c, 0x6c, 0x42, 0x61, 0x72,
	0x73, 0x56, 0x41, 0x6c, 0x77, 0x61, 0x79, 0x73, 0x08, 0x0b, 0x21, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x28,
}

// PostProcessOptions configures post-unpack patching, markers, and env.sh generation.
type PostProcessOptions struct {
	Context    context.Context // stops mkroot.py when it is cancelled
	Root       string
	Manifest   *Manifest
	SkipPatch  bool
	MkrootPath string
	PythonPath string
	Progress   io.Writer
	RunCommand func(name string, args ...string) error
}

// PostProcessResult reports what was finalized after unpacking a bundle.
type PostProcessResult struct {
	EnvFile        string
	PatchedDxroot  bool
	PatchedSimroot bool
	// Unpatched names the shared caches that are present but not patched (--skip-patch).
	Unpatched  []string
	MkrootUsed string
}

// PostProcess runs optional mkroot.py patching strictly on newly unpacked components,
// creates required runtime directories, .GlobalPreferences.plist, and markers
// (.inix-dxroot / .inix-simroot), and writes <root>/env.sh.
func PostProcess(opts PostProcessOptions) (PostProcessResult, error) {
	if strings.TrimSpace(opts.Root) == "" {
		return PostProcessResult{}, fmt.Errorf("root directory is required")
	}
	absRoot, err := filepath.Abs(opts.Root)
	if err != nil {
		return PostProcessResult{}, fmt.Errorf("resolve root: %w", err)
	}

	ctx := opts.Context
	if ctx == nil {
		ctx = context.Background()
	}

	res := PostProcessResult{}
	pythonBin := opts.PythonPath
	if pythonBin == "" {
		pythonBin = "python3"
	}

	removeMkroot := func() {}
	var lastStderr bytes.Buffer
	runCmd := opts.RunCommand
	if runCmd == nil {
		runCmd = func(name string, args ...string) error {
			lastStderr.Reset()
			cmd := exec.CommandContext(ctx, name, args...)
			if opts.Progress != nil {
				cmd.Stdout = opts.Progress
				cmd.Stderr = io.MultiWriter(opts.Progress, &lastStderr)
			} else {
				cmd.Stderr = &lastStderr
			}
			return cmd.Run()
		}
	}

	mkroot := opts.MkrootPath
	needMkroot := func() error {
		if mkroot != "" {
			return nil
		}
		script, cleanup, err := mkrootScript()
		if err != nil {
			return err
		}
		mkroot, removeMkroot = script, cleanup
		return nil
	}
	defer func() { removeMkroot() }()

	appName := "Xcode.app"
	simRuntime := "unknown"
	if opts.Manifest != nil {
		appName = sanitizeMarkerValue(opts.Manifest.Xcode.AppName, "Xcode.app")
		simRuntime = sanitizeMarkerValue(opts.Manifest.SimRuntime, "unknown")
	}

	// Gate non-idempotent patching strictly on components unpacked in this pull.
	unpackedDxroot := opts.Manifest == nil || manifestHasComponent(opts.Manifest, ComponentDxroot)
	unpackedSimroot := opts.Manifest == nil || manifestHasComponent(opts.Manifest, ComponentSimroot)

	// 1. Finalize dxroot
	dxrootDir := filepath.Join(absRoot, "dxroot")
	if unpackedDxroot && isDirPath(dxrootDir) {
		mdsDir := filepath.Join(dxrootDir, "var", "db", "mds", "messages")
		if err := os.MkdirAll(mdsDir, 0o777); err != nil {
			return res, fmt.Errorf("create %s: %w", mdsDir, err)
		}
		if err := os.Chmod(mdsDir, os.ModeSticky|0o777); err != nil {
			return res, fmt.Errorf("chmod 01777 %s: %w", mdsDir, err)
		}

		// Pin AppleShowScrollBars=Always (matching scripts/darwinuser/fetchroot.sh:24-28).
		globalPrefsPath := filepath.Join(dxrootDir, "Library", "Preferences", ".GlobalPreferences.plist")
		if err := atomicWriteFile(globalPrefsPath, globalPreferencesPlistBytes, 0o644); err != nil {
			return res, fmt.Errorf("write .GlobalPreferences.plist: %w", err)
		}

		dyldDir := filepath.Join(dxrootDir, "System", "Library", "dyld")
		dyldCache := filepath.Join(dyldDir, "dyld_shared_cache_arm64e")
		patchedMarker := filepath.Join(dyldDir, ".inix-patched")
		unpatched := isFilePath(dyldCache) && !isFilePath(patchedMarker)
		if unpatched && opts.SkipPatch {
			res.Unpatched = append(res.Unpatched, dyldCache)
		} else if unpatched {
			if err := needMkroot(); err != nil {
				return res, err
			}
			for _, sub := range []string{"patch", "unpac", "prebind", "jitperm"} {
				if opts.Progress != nil {
					fmt.Fprintf(opts.Progress, "mkroot.py %s %s\n", sub, dxrootDir)
				}
				if err := runCmd(pythonBin, "-I", mkroot, sub, dxrootDir); err != nil {
					return res, formatMkrootError(sub, lastStderr.String(), err)
				}
			}
			if err := atomicWriteFile(patchedMarker, []byte("patched\n"), 0o644); err != nil {
				return res, fmt.Errorf("write %s: %w", patchedMarker, err)
			}
			res.PatchedDxroot = true
			res.MkrootUsed = mkroot
		}

		markerBody := fmt.Sprintf("app %s\nschema %s\n", appName, ManifestSchema)
		if err := atomicWriteFile(filepath.Join(dxrootDir, ".inix-dxroot"), []byte(markerBody), 0o644); err != nil {
			return res, fmt.Errorf("write .inix-dxroot: %w", err)
		}
	}

	// 2. Finalize simroot
	simrootDir := filepath.Join(absRoot, "simroot")
	if unpackedSimroot && isDirPath(simrootDir) {
		relRuntime := filepath.Join("Runtime.simruntime", "Contents", "Resources", "RuntimeRoot")
		runtimeRoot := filepath.Join(simrootDir, relRuntime)
		compatLink := filepath.Join(simrootDir, "RuntimeRoot")
		if isDirPath(runtimeRoot) {
			if _, err := os.Lstat(compatLink); os.IsNotExist(err) {
				_ = os.Symlink(relRuntime, compatLink)
			}
		}

		simCacheDir := filepath.Join(runtimeRoot, "System", "Library", "Caches", "com.apple.dyld")
		simCache := filepath.Join(simCacheDir, "dyld_sim_shared_cache_arm64")
		simPatchedMarker := filepath.Join(simCacheDir, ".inix-patched")
		simUnpatched := isFilePath(simCache) && !isFilePath(simPatchedMarker)
		if simUnpatched && opts.SkipPatch {
			res.Unpatched = append(res.Unpatched, simCache)
		} else if simUnpatched {
			if err := needMkroot(); err != nil {
				return res, err
			}
			for _, sub := range []string{"simpatch", "simunpac", "simjitperm"} {
				if opts.Progress != nil {
					fmt.Fprintf(opts.Progress, "mkroot.py %s %s\n", sub, runtimeRoot)
				}
				if err := runCmd(pythonBin, "-I", mkroot, sub, runtimeRoot); err != nil {
					return res, formatMkrootError(sub, lastStderr.String(), err)
				}
			}
			if err := atomicWriteFile(simPatchedMarker, []byte("patched\n"), 0o644); err != nil {
				return res, fmt.Errorf("write %s: %w", simPatchedMarker, err)
			}
			res.PatchedSimroot = true
			res.MkrootUsed = mkroot
		}

		markerBody := fmt.Sprintf("runtime %s\napp %s\nschema %s\n", simRuntime, appName, ManifestSchema)
		if err := atomicWriteFile(filepath.Join(simrootDir, ".inix-simroot"), []byte(markerBody), 0o644); err != nil {
			return res, fmt.Errorf("write .inix-simroot: %w", err)
		}
	}

	// 3. Generate <root>/env.sh
	envFile, err := WriteEnvFile(absRoot)
	if err != nil {
		return res, err
	}
	res.EnvFile = envFile

	return res, nil
}

// WriteEnvFile writes <root>/env.sh exporting iNIX Apple SDK and runtime environment variables.
// Paths resolve dynamically against INIX_ROOT (defaulting to the host root path) so the same
// env.sh works both natively on the host and inside a container where the root is mounted at
// /inix-root with INIX_ROOT=/inix-root.
func WriteEnvFile(root string) (string, error) {
	absRoot, err := filepath.Abs(root)
	if err != nil {
		return "", fmt.Errorf("resolve root: %w", err)
	}

	var b strings.Builder
	b.WriteString("# Generated by inix pull\n")
	writeDefaultRoot(&b, absRoot)
	b.WriteString("export INIX_LOCAL_ROOT=\"${INIX_ROOT}\"\n")

	sdkChecks := []struct {
		envVar   string
		platform string
	}{
		{"INIX_SDK_MACOSX", "MacOSX"},
		{"INIX_SDK_IPHONEOS", "iPhoneOS"},
		{"INIX_SDK_IPHONESIMULATOR", "iPhoneSimulator"},
	}
	for _, sc := range sdkChecks {
		relSDK := filepath.Join("xcode-inputs", "sdks", sc.platform+".platform", "Developer", "SDKs", sc.platform+".sdk")
		if isDirPath(filepath.Join(absRoot, relSDK)) {
			writeRootExport(&b, sc.envVar, relSDK)
		}
	}

	if isDirPath(filepath.Join(absRoot, "dxroot")) {
		writeRootExport(&b, "DXROOT", "dxroot")
	}

	simrootDir := filepath.Join(absRoot, "simroot")
	if isDirPath(simrootDir) {
		writeRootExport(&b, "SIMROOT_HOME", "simroot")
		relRuntimeRoot := filepath.Join("simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot")
		if isDirPath(filepath.Join(absRoot, relRuntimeRoot)) {
			writeRootExport(&b, "SIMROOT", relRuntimeRoot)
		}
		writeRootExport(&b, "INIX_SIM_DEVELOPER", filepath.Join("simroot", "Developer"))
	}

	if isDirPath(filepath.Join(absRoot, "metal")) {
		writeRootExport(&b, "INIX_METAL_ROOT", "metal")
	}

	envPath := filepath.Join(absRoot, "env.sh")
	if err := atomicWriteFile(envPath, []byte(b.String()), 0o644); err != nil {
		return "", fmt.Errorf("write %s: %w", envPath, err)
	}
	return envPath, nil
}

func writeDefaultRoot(b *strings.Builder, absRoot string) {
	escaped := strings.ReplaceAll(absRoot, "'", `'\''`)
	fmt.Fprintf(b, "if [ -z \"${INIX_ROOT:-}\" ]; then\n  INIX_ROOT='%s'\nfi\n", escaped)
	b.WriteString("export INIX_ROOT\n")
}

func writeRootExport(b *strings.Builder, key, relPath string) {
	// relPath is a clean relative path with no shell metacharacters.
	fmt.Fprintf(b, "export %s=\"${INIX_ROOT}/%s\"\n", key, filepath.ToSlash(relPath))
}

func manifestHasComponent(m *Manifest, name string) bool {
	if m == nil {
		return false
	}
	for _, c := range m.Components {
		if c.Name == name {
			return true
		}
	}
	return false
}

func sanitizeMarkerValue(val, fallback string) string {
	cleaned := strings.NewReplacer("\r", "", "\n", "", "\x00", "").Replace(val)
	cleaned = strings.TrimSpace(cleaned)
	if cleaned == "" {
		return fallback
	}
	return cleaned
}

func formatMkrootError(sub, stderrText string, err error) error {
	if sub == "unpac" || sub == "simunpac" {
		combined := stderrText + " " + err.Error()
		if strings.Contains(combined, "No module named 'numpy'") || strings.Contains(strings.ToLower(combined), "numpy") {
			return fmt.Errorf("mkroot.py %s failed: python3 numpy is required (install python3-numpy or set INIX_PYDEPS to a directory containing numpy): %w", sub, err)
		}
	}
	return fmt.Errorf("mkroot.py %s failed: %w", sub, err)
}

// atomicWriteFile unlinks any existing target (never following symlinks) and writes data
// via a temporary file + atomic rename in the same directory.
func atomicWriteFile(dest string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(dest)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	f, err := os.CreateTemp(dir, ".inix-tmp-*")
	if err != nil {
		return err
	}
	tmpPath := f.Name()
	committed := false
	defer func() {
		if !committed {
			_ = os.Remove(tmpPath)
		}
	}()

	if _, err := f.Write(data); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Chmod(perm); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	if fi, lerr := os.Lstat(dest); lerr == nil && fi.Mode()&os.ModeSymlink != 0 {
		if err := os.Remove(dest); err != nil {
			return err
		}
	}
	if err := os.Rename(tmpPath, dest); err != nil {
		return err
	}
	committed = true
	return nil
}

// mkrootScript returns the path of mkroot.py and a function that removes it when it is a
// temporary copy. INIX_REPO selects the script of a checkout. Otherwise the copy inside this
// binary is used. The current folder is never searched: it can hold untrusted code.
func mkrootScript() (string, func(), error) {
	if repo := strings.TrimSpace(os.Getenv("INIX_REPO")); repo != "" {
		p := filepath.Join(repo, "scripts", "darwinuser", "mkroot.py")
		if !isFilePath(p) {
			return "", nil, fmt.Errorf("INIX_REPO is set, but %s does not exist", p)
		}
		return p, func() {}, nil
	}
	dir, err := os.MkdirTemp("", "inix-mkroot-*")
	if err != nil {
		return "", nil, fmt.Errorf("create a folder for mkroot.py: %w", err)
	}
	cleanup := func() { _ = os.RemoveAll(dir) }
	p := filepath.Join(dir, "mkroot.py")
	if err := os.WriteFile(p, scripts.Mkroot, 0o600); err != nil {
		cleanup()
		return "", nil, fmt.Errorf("write mkroot.py: %w", err)
	}
	return p, cleanup, nil
}

// CheckPatchTools reports an error when python3 or numpy, which mkroot.py needs, is missing.
func CheckPatchTools() error {
	cmd := exec.Command("python3", "-I", "-c", `import os, sys
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []
import numpy`)
	if out, err := cmd.CombinedOutput(); err != nil {
		return fmt.Errorf("python3 with numpy is required to patch the dyld shared caches (install python3-numpy, or set INIX_PYDEPS to a folder that holds numpy): %w: %s", err, lastLine(string(out)))
	}
	return nil
}

func lastLine(s string) string {
	s = strings.TrimSpace(s)
	return s[strings.LastIndexByte(s, '\n')+1:]
}

func isFilePath(p string) bool {
	if p == "" {
		return false
	}
	info, err := os.Stat(p)
	return err == nil && !info.IsDir()
}
