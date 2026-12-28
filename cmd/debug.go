package cmd

import (
	"fmt"
	"os"

	"github.com/spf13/cobra"
)

const debugDetails = `Connects an iOS, tvOS, watchOS or visionOS application to host LLDB through
pymobiledevice3 developer debugserver start-server. On iOS 17 and later,
--rsd-address selects the Remote Service Discovery host:port endpoint; otherwise
--udid selects the USB device. The bridge binds 127.0.0.1 only and tears
down the tunnel when LLDB exits. Python is invoked with -I.

Options are --udid, --bundle-id, --platform, --port, --rsd-address, --network, --remote-host, --remote-port,
--pymobiledevice3, --lldb, --executable, --pid and --startup-timeout. Use --self-test for offline checks.`

var debugCmd = &cobra.Command{
	Use:                "debug [options]",
	Short:              "Attach host LLDB to an on-device debugserver",
	Long:               debugDetails,
	DisableFlagParsing: true,
	Run: func(c *cobra.Command, args []string) {
		if len(args) > 0 && (args[0] == "-h" || args[0] == "--help") {
			_ = c.Help()
			return
		}
		code, err := runPythonTool(c.InOrStdin(), c.OutOrStdout(), c.ErrOrStderr(), "scripts/debug/remote_lldb.py", args)
		if err != nil {
			fmt.Fprintln(c.ErrOrStderr(), "inix debug:", err)
		}
		if code != 0 {
			os.Exit(code)
		}
	},
}

func init() { rootCmd.AddCommand(debugCmd) }
