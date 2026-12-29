package cmd

import (
	"fmt"
	"os"

	"github.com/spf13/cobra"
)

const deviceToolScript = "scripts/device/cli.py"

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
			code, err := runPythonTool(cmd.InOrStdin(), cmd.OutOrStdout(), cmd.ErrOrStderr(),
				deviceToolScript, append([]string{cmd.Name()}, args...))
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
