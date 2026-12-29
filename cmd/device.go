package cmd

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/spf13/cobra"

	"inix/inix/internal"
	deviceassets "inix/inix/scripts/device"
)

const deviceToolScript = "scripts/device/cli.py"

func deviceAssetsHash() string {
	h := sha256.New()
	fmt.Fprintf(h, "cli.py\x00%d\x00", len(deviceassets.CliPy))
	h.Write(deviceassets.CliPy)
	fmt.Fprintf(h, "\x00requirements.txt\x00%d\x00", len(deviceassets.RequirementsTxt))
	h.Write(deviceassets.RequirementsTxt)
	return hex.EncodeToString(h.Sum(nil))
}

func deviceCacheBase() (string, error) {
	if xdg := strings.TrimSpace(os.Getenv("XDG_CACHE_HOME")); xdg != "" && filepath.IsAbs(xdg) {
		return xdg, nil
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return "", fmt.Errorf("resolve cache home: %w", err)
	}
	return filepath.Join(home, ".cache"), nil
}

func ensureSafeDir(dir string, forbidMask os.FileMode) error {
	info, err := os.Lstat(dir)
	if err != nil {
		if os.IsNotExist(err) {
			if mkErr := os.Mkdir(dir, 0o700); mkErr != nil && !os.IsExist(mkErr) {
				return mkErr
			}
			info, err = os.Lstat(dir)
			if err != nil {
				return err
			}
		} else {
			return err
		}
	}
	if info.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("refusing to follow symlinked cache directory: %s", dir)
	}
	if !info.IsDir() {
		return fmt.Errorf("cache path is not a directory: %s", dir)
	}
	if err := checkCacheOwnership(info, dir, forbidMask); err != nil {
		return err
	}
	return nil
}

func writeEmbeddedFile(dir, name string, data []byte) error {
	target := filepath.Join(dir, name)
	if info, err := os.Lstat(target); err == nil {
		if info.Mode()&os.ModeSymlink != 0 {
			return fmt.Errorf("refusing to follow symlinked cache file: %s", target)
		}
		if !info.Mode().IsRegular() {
			return fmt.Errorf("cache path is not a regular file: %s", target)
		}
		if err := checkCacheOwnership(info, target, 0o077); err != nil {
			return err
		}
		if info.Size() == int64(len(data)) {
			existing, readErr := os.ReadFile(target)
			if readErr == nil && bytes.Equal(existing, data) {
				return nil
			}
		}
	} else if !os.IsNotExist(err) {
		return err
	}

	tmp, err := os.CreateTemp(dir, name+".tmp-*")
	if err != nil {
		return err
	}
	tmpPath := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpPath)
		}
	}()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Chmod(0o600); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpPath, target); err != nil {
		return err
	}
	cleanup = false
	return nil
}

func ensureEmbeddedDeviceTool() (string, error) {
	base, err := deviceCacheBase()
	if err != nil {
		return "", err
	}
	if err := os.MkdirAll(base, 0o700); err != nil {
		return "", fmt.Errorf("create cache base directory %s: %w", base, err)
	}
	dir := base
	for _, entry := range []struct {
		part       string
		forbidMask os.FileMode
	}{
		{part: "inix", forbidMask: 0o022},
		{part: "tools", forbidMask: 0o022},
		{part: "device", forbidMask: 0o022},
		{part: deviceAssetsHash(), forbidMask: 0o077},
	} {
		dir = filepath.Join(dir, entry.part)
		if err := ensureSafeDir(dir, entry.forbidMask); err != nil {
			return "", err
		}
	}
	for _, asset := range []struct {
		name string
		data []byte
	}{
		{name: "cli.py", data: deviceassets.CliPy},
		{name: "requirements.txt", data: deviceassets.RequirementsTxt},
	} {
		if err := writeEmbeddedFile(dir, asset.name, asset.data); err != nil {
			return "", err
		}
	}
	return filepath.Join(dir, "cli.py"), nil
}

func resolveDeviceScript() (string, error) {
	if repo, err := internal.RepoRoot(); err == nil {
		candidate := filepath.Join(repo, deviceToolScript)
		if info, statErr := os.Stat(candidate); statErr == nil && !info.IsDir() {
			return candidate, nil
		}
	}
	return ensureEmbeddedDeviceTool()
}

func runDeviceTool(stdin io.Reader, stdout, stderr io.Writer, args []string) (int, error) {
	scriptPath, err := resolveDeviceScript()
	if err != nil {
		return internal.ExitFail, err
	}
	command := exec.Command("python3", append([]string{"-I", scriptPath}, args...)...)
	command.Stdin, command.Stdout, command.Stderr = stdin, stdout, stderr
	if err := command.Run(); err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			return exitErr.ExitCode(), nil
		}
		return internal.ExitFail, fmt.Errorf("run %s: %w", deviceToolScript, err)
	}
	return 0, nil
}

var deviceCmd = &cobra.Command{
	Use:   "device",
	Short: "List, pair, configure, and install apps on physical iOS devices",
	Long: `Manage physical iOS devices over USB (Linux usbmuxd or macOS) and wirelessly
over Wi-Fi or Tailscale TCP once a pairing record has been exported.

On first use, scripts/device/cli.py creates a private isolated virtualenv under
${XDG_CACHE_HOME:-~/.cache}/inix/device-venv with pinned requirements so it never
touches system Python or hits PEP 668 externally-managed-environment errors.`,
}

func newDeviceSubcommand(use, short, details string) *cobra.Command {
	return &cobra.Command{
		Use:                use,
		Short:              short,
		Long:               details,
		DisableFlagParsing: true,
		Run: func(cmd *cobra.Command, args []string) {
			code, err := runDeviceTool(cmd.InOrStdin(), cmd.OutOrStdout(), cmd.ErrOrStderr(),
				append([]string{cmd.Name()}, args...))
			if err != nil {
				fmt.Fprintln(cmd.ErrOrStderr(), "inix device:", err)
			}
			if code != 0 {
				os.Exit(code)
			}
		},
	}
}

func init() {
	deviceCmd.AddCommand(
		newDeviceSubcommand(
			"list [--json]",
			"List USB and Wi-Fi/mDNS discovered iOS devices",
			"Lists discovered iOS devices with UDID, connection type, name, iOS version, and Developer Mode status.",
		),
		newDeviceSubcommand(
			"reveal-developer-mode [--udid UDID] [--host IP --pairing PATH] [--enable] [--json]",
			"Reveal the hidden iOS Developer Mode toggle via AMFI",
			"Reveals the Developer Mode toggle in Settings -> Privacy & Security over USB or over Wi-Fi/Tailscale TCP with --host and --pairing.",
		),
		newDeviceSubcommand(
			"pair [--udid UDID] [--output PATH] [--enable-wifi] [--force] [--json]",
			"Pair a USB-connected iPhone and optionally export a pairing plist",
			"Pairs a USB-connected device (requiring one-time physical Trust This Computer), optionally enables Wi-Fi lockdown, and exports a mode 0600 device.mobiledevicepairing plist.",
		),
		newDeviceSubcommand(
			"enable-wifi [--udid UDID] [--json]",
			"Enable Wi-Fi lockdown connections on a paired USB device",
			"Sets com.apple.mobile.wireless_lockdown EnableWifiConnections to true on a paired USB-connected iOS device.",
		),
		newDeviceSubcommand(
			"install --ipa PATH [--udid UDID] [--host IP --pairing PATH] [--json]",
			"Install a signed .ipa over USB or Wi-Fi/Tailscale TCP",
			"Installs a signed .ipa on an iOS device over USB or directly over TCP port 62078 using --host and --pairing.",
		),
		newDeviceSubcommand(
			"status [--udid UDID] [--host IP --pairing PATH] [--json]",
			"Show device info, Developer Mode, Wi-Fi lockdown, and connectivity state",
			"Queries device metadata, Developer Mode status, and Wi-Fi lockdown status over USB or over Wi-Fi/Tailscale TCP using --host and --pairing.",
		),
	)
	rootCmd.AddCommand(deviceCmd)
}
