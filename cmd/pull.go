package cmd

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"inix/inix/internal"
	"inix/inix/internal/applepack"
	"inix/inix/internal/container"
	"io"
	"net/url"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"unicode"

	"github.com/spf13/cobra"
)

const (
	PullKindArchive = "archive"
	PullKindSSH     = "ssh"

	installCommand = "curl -fsSL https://github.com/DynacomSolutions/iNIX/releases/latest/download/install.sh | sh"
)

// PullTarget describes whether `inix pull` was given a local archive or an SSH host.
type PullTarget struct {
	Kind        string // PullKindArchive or PullKindSSH
	ArchivePath string
	SSHHost     string
	SSHPort     string
}

var (
	pullRoot        string
	pullComponents  string
	pullXcode       string
	pullSSHPort     string
	pullSSHIdentity string
	pullSkipPatch   bool
	pullNoDoctor    bool
)

var pullCmd = &cobra.Command{
	Use:   "pull <user@host | archive-path>",
	Short: "Import Apple SDKs, Darwin root, and iOS Simulator runtime from a Mac over SSH or a local bundle",
	Long: `Unpacks a local 'inix pack' archive or streams one directly from a Mac over SSH
into the local iNIX root, patches the dyld shared caches (python3 with numpy, unless --skip-patch is set), writes env.sh, and verifies with 'inix doctor'.`,
	Args: cobra.ExactArgs(1),
	Run: func(cmd *cobra.Command, args []string) {
		ctx, stop := interruptContext()
		defer stop()
		opts := pullCLIOptions{
			Context:     ctx,
			Target:      args[0],
			Root:        pullRoot,
			Components:  pullComponents,
			Xcode:       pullXcode,
			SSHPort:     pullSSHPort,
			SSHIdentity: pullSSHIdentity,
			SkipPatch:   pullSkipPatch,
			NoDoctor:    pullNoDoctor,
		}
		if err := runPull(cmd.OutOrStdout(), cmd.ErrOrStderr(), opts); err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
			if isUsageError(err) {
				os.Exit(internal.ExitUsage)
			}
			if isInterrupted(err) {
				os.Exit(exitInterrupted)
			}
			os.Exit(1)
		}
	},
}

type pullCLIOptions struct {
	Context     context.Context
	Target      string
	Root        string
	Components  string
	Xcode       string
	SSHPort     string
	SSHIdentity string
	SkipPatch   bool
	NoDoctor    bool
	// Optional overrides for testing.
	MkrootPath string
	SSHBinary  string
}

// ValidateSSHHost rejects empty hosts, leading-dash option injection, and whitespace or control characters.
func ValidateSSHHost(host string) error {
	if host == "" {
		return fmt.Errorf("SSH host must not be empty")
	}
	if strings.HasPrefix(host, "-") {
		return fmt.Errorf("invalid SSH host %q: must not start with '-'", host)
	}
	for _, r := range host {
		if unicode.IsSpace(r) || unicode.IsControl(r) {
			return fmt.Errorf("invalid SSH host %q: must not contain whitespace or control characters", host)
		}
	}
	if idx := strings.LastIndex(host, "@"); idx >= 0 {
		userPart := host[:idx]
		hostPart := host[idx+1:]
		if userPart == "" || hostPart == "" {
			return fmt.Errorf("invalid SSH host %q: expected user@host", host)
		}
		if strings.HasPrefix(hostPart, "-") {
			return fmt.Errorf("invalid SSH host %q: hostname must not start with '-'", host)
		}
	}
	return nil
}

// ValidateSSHPort verifies that port is a decimal TCP port in 1..65535.
func ValidateSSHPort(port string) error {
	if port == "" {
		return nil
	}
	for _, r := range port {
		if r < '0' || r > '9' {
			return fmt.Errorf("invalid SSH port %q: must be numeric (1..65535)", port)
		}
	}
	n, err := strconv.Atoi(port)
	if err != nil || n < 1 || n > 65535 {
		return fmt.Errorf("invalid SSH port %q: must be between 1 and 65535", port)
	}
	return nil
}

// ClassifyPullTarget determines whether raw refers to a local archive path or an SSH target.
func ClassifyPullTarget(raw string) (PullTarget, error) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return PullTarget{}, fmt.Errorf("pull target must not be empty")
	}

	if strings.HasPrefix(raw, "ssh://") {
		u, err := url.Parse(raw)
		if err != nil {
			return PullTarget{}, fmt.Errorf("invalid ssh URL %q: %w", raw, err)
		}
		host := u.Hostname()
		if host == "" {
			return PullTarget{}, fmt.Errorf("ssh URL %q is missing host", raw)
		}
		if err := ValidateSSHHost(host); err != nil {
			return PullTarget{}, err
		}
		sshTarget := host
		if u.User != nil && u.User.Username() != "" {
			sshTarget = u.User.Username() + "@" + host
		}
		if err := ValidateSSHHost(sshTarget); err != nil {
			return PullTarget{}, err
		}
		port := u.Port()
		if err := ValidateSSHPort(port); err != nil {
			return PullTarget{}, err
		}
		return PullTarget{
			Kind:    PullKindSSH,
			SSHHost: sshTarget,
			SSHPort: port,
		}, nil
	}

	expanded := container.ExpandTilde(raw, nil)
	if info, err := os.Stat(expanded); err == nil && !info.IsDir() {
		return PullTarget{
			Kind:        PullKindArchive,
			ArchivePath: expanded,
		}, nil
	}

	lower := strings.ToLower(raw)
	if strings.HasPrefix(raw, "/") ||
		strings.HasPrefix(raw, "./") ||
		strings.HasPrefix(raw, "../") ||
		strings.HasPrefix(raw, "~/") ||
		strings.HasSuffix(lower, ".tar.gz") ||
		strings.HasSuffix(lower, ".tgz") ||
		strings.HasSuffix(lower, ".tar") {
		return PullTarget{
			Kind:        PullKindArchive,
			ArchivePath: expanded,
		}, nil
	}

	if err := ValidateSSHHost(raw); err != nil {
		return PullTarget{}, err
	}

	return PullTarget{
		Kind:    PullKindSSH,
		SSHHost: raw,
	}, nil
}

func buildRemotePackCommand(components []string, xcodePath string) string {
	var args []string
	args = append(args, "inix", "pack", "-o", "-")
	if len(components) > 0 {
		args = append(args, "--components", shellQuote(strings.Join(components, ",")))
	}
	if strings.TrimSpace(xcodePath) != "" {
		args = append(args, "--xcode", shellQuote(xcodePath))
	}
	inner := fmt.Sprintf(
		`PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:$HOME/.local/bin"; export PATH; if ! command -v inix >/dev/null 2>&1; then echo "inix: not installed on remote Mac" >&2; exit 127; fi; exec %s`,
		strings.Join(args, " "),
	)
	// Wrap in `sh -lc` so non-POSIX login shells on macOS (fish, tcsh) execute cleanly.
	return "sh -lc " + shellQuote(inner)
}

func shellQuote(s string) string {
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

func runPull(stdout, stderr io.Writer, opts pullCLIOptions) error {
	target, err := ClassifyPullTarget(opts.Target)
	if err != nil {
		return usageError{err: err}
	}

	var comps []string
	if strings.TrimSpace(opts.Components) != "" {
		comps, err = applepack.ParseComponents(opts.Components)
		if err != nil {
			return usageError{err: err}
		}
	}

	if target.Kind == PullKindArchive && strings.TrimSpace(opts.Xcode) != "" {
		return usageError{err: fmt.Errorf("--xcode is only supported when pulling from a remote Mac over SSH")}
	}

	ctx := opts.Context
	if ctx == nil {
		ctx = context.Background()
	}
	root := container.ResolveRoot(opts.Root, nil)

	// Report a missing patch tool before the transfer of many gigabytes, not after it.
	if !opts.SkipPatch && opts.MkrootPath == "" {
		expected := comps
		if len(expected) == 0 && target.Kind == PullKindSSH {
			expected = applepack.DefaultComponents
		}
		needsPatch := applepack.HasComponent(expected, applepack.ComponentDxroot) || applepack.HasComponent(expected, applepack.ComponentSimroot)
		if needsPatch || len(expected) == 0 {
			if err := applepack.CheckPatchTools(); err != nil {
				if needsPatch {
					return fmt.Errorf("%w (use --skip-patch to import without patching)", err)
				}
				fmt.Fprintf(stderr, "inix pull: warning: %v\n", err)
			}
		}
	}

	var manifest *applepack.Manifest
	switch target.Kind {
	case PullKindArchive:
		f, err := os.Open(target.ArchivePath)
		if err != nil {
			return fmt.Errorf("open archive %s: %w", target.ArchivePath, err)
		}
		manifest, err = applepack.Unpack(f, applepack.UnpackOptions{
			Context:    ctx,
			DestDir:    root,
			Components: comps,
			Progress:   stderr,
		})
		_ = f.Close()
		if err != nil {
			return fmt.Errorf("unpack %s: %w", target.ArchivePath, err)
		}

	case PullKindSSH:
		if err := ValidateSSHHost(target.SSHHost); err != nil {
			return usageError{err: err}
		}
		sshBin := opts.SSHBinary
		if sshBin == "" {
			sshBin = "ssh"
		}
		port := strings.TrimSpace(opts.SSHPort)
		if port == "" {
			port = target.SSHPort
		}
		if err := ValidateSSHPort(port); err != nil {
			return usageError{err: err}
		}
		var sshArgs []string
		if port != "" {
			sshArgs = append(sshArgs, "-p", port)
		}
		if strings.TrimSpace(opts.SSHIdentity) != "" {
			sshArgs = append(sshArgs, "-i", container.ExpandTilde(opts.SSHIdentity, nil))
		}
		sshArgs = append(sshArgs, "--", target.SSHHost, buildRemotePackCommand(comps, opts.Xcode))

		sshCmd := exec.CommandContext(ctx, sshBin, sshArgs...)
		pipeOut, err := sshCmd.StdoutPipe()
		if err != nil {
			return fmt.Errorf("open ssh stdout pipe: %w", err)
		}
		var sshStderr bytes.Buffer
		sshCmd.Stderr = io.MultiWriter(stderr, &sshStderr)

		if err := sshCmd.Start(); err != nil {
			return fmt.Errorf("start ssh: %w", err)
		}

		var unpackErr error
		manifest, unpackErr = applepack.Unpack(pipeOut, applepack.UnpackOptions{
			Context:    ctx,
			DestDir:    root,
			Components: comps,
			Progress:   stderr,
		})
		_ = pipeOut.Close()
		waitErr := sshCmd.Wait()
		if err := ctx.Err(); err != nil {
			return fmt.Errorf("ssh pull from %s: %w", target.SSHHost, err)
		}

		if waitErr != nil {
			var exitErr *exec.ExitError
			if errors.As(waitErr, &exitErr) && exitErr.ExitCode() == 127 {
				return fmt.Errorf("inix is not installed on remote Mac %q. Install it on the Mac with:\n  %s", target.SSHHost, installCommand)
			}
			if strings.Contains(sshStderr.String(), "not installed on remote Mac") {
				return fmt.Errorf("inix is not installed on remote Mac %q. Install it on the Mac with:\n  %s", target.SSHHost, installCommand)
			}
			if unpackErr != nil {
				return fmt.Errorf("ssh pull from %s failed: %v (unpack: %w)", target.SSHHost, waitErr, unpackErr)
			}
			return fmt.Errorf("ssh pull from %s failed: %w", target.SSHHost, waitErr)
		}
		if unpackErr != nil {
			return fmt.Errorf("unpack ssh stream from %s: %w", target.SSHHost, unpackErr)
		}

	default:
		return fmt.Errorf("unsupported pull target kind %q", target.Kind)
	}

	postRes, err := applepack.PostProcess(applepack.PostProcessOptions{
		Context:    ctx,
		Root:       root,
		Manifest:   manifest,
		SkipPatch:  opts.SkipPatch,
		MkrootPath: opts.MkrootPath,
		Progress:   stderr,
	})
	if ctxErr := ctx.Err(); ctxErr != nil {
		return fmt.Errorf("post-process unpacked assets: %w (the shared caches can be partly patched: pull again)", ctxErr)
	}
	if err != nil {
		return fmt.Errorf("post-process unpacked assets: %w", err)
	}
	for _, cache := range postRes.Unpatched {
		fmt.Fprintf(stderr, "inix pull: warning: %s is not patched, so dxrun cannot use it. Pull again without --skip-patch.\n", cache)
	}

	var compNames []string
	if manifest != nil {
		for _, c := range manifest.Components {
			compNames = append(compNames, c.Name)
		}
	}
	fmt.Fprintf(stdout, "Pulled %s into %s\n", strings.Join(compNames, ", "), root)
	fmt.Fprintf(stdout, "Environment file written to %s (run: source %s)\n", postRes.EnvFile, postRes.EnvFile)

	if !opts.NoDoctor {
		rep, docErr := internal.RunDoctor(internal.DoctorOptions{
			Root: root,
			Mode: internal.DoctorModeAuto,
		})
		if docErr != nil {
			return docErr
		}
		fmt.Fprintln(stdout)
		if err := internal.FormatDoctorTable(stdout, rep); err != nil {
			return err
		}
	}

	return nil
}

func init() {
	pullCmd.Flags().StringVar(&pullRoot, "root", "", "target local iNIX root (defaults to $INIX_ROOT, $INIX_LOCAL_ROOT, $INIX_HOME, or $HOME/.inix)")
	pullCmd.Flags().StringVar(&pullComponents, "components", "", "comma-separated components to pull (filtered on remote Mac or local archive)")
	pullCmd.Flags().StringVar(&pullXcode, "xcode", "", "remote Xcode.app path override (SSH mode)")
	pullCmd.Flags().StringVar(&pullSSHPort, "ssh-port", "", "SSH port override")
	pullCmd.Flags().StringVar(&pullSSHIdentity, "ssh-identity", "", "SSH identity file (-i)")
	pullCmd.Flags().BoolVar(&pullSkipPatch, "skip-patch", false, "skip mkroot.py shared cache patching after unpack")
	pullCmd.Flags().BoolVar(&pullNoDoctor, "no-doctor", false, "skip running 'inix doctor' after pull")
	rootCmd.AddCommand(pullCmd)
}
