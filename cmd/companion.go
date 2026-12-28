package cmd

import (
	"fmt"
	"os"

	"github.com/spf13/cobra"
)

func init() {
	rootCmd.AddCommand(&cobra.Command{
		Use:                "companion-bootstrap --udid UDID --anisette URL [options]",
		Short:              "Pair a USB device, sign and install the iNIX companion and probe",
		DisableFlagParsing: true,
		Run: func(cmd *cobra.Command, args []string) {
			code, err := runPythonTool(cmd.InOrStdin(), cmd.OutOrStdout(), cmd.ErrOrStderr(),
				"scripts/signing/personal_team/cli.py", args)
			if err != nil {
				fmt.Fprintln(cmd.ErrOrStderr(), "inix companion-bootstrap:", err)
			}
			if code != 0 {
				os.Exit(code)
			}
		},
	})
}
