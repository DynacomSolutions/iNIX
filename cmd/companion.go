package cmd

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"

	"github.com/spf13/cobra"

	"inix/inix/internal"
)

func init() {
	rootCmd.AddCommand(&cobra.Command{
		Use:                "companion-bootstrap --udid UDID --anisette URL [options]",
		Short:              "Pair a USB device, sign and install the iNIX companion and probe",
		DisableFlagParsing: true,
		Run: func(cmd *cobra.Command, args []string) {
			root, err := internal.RepoRoot()
			if err != nil {
				fmt.Fprintln(cmd.ErrOrStderr(), err)
				os.Exit(internal.ExitUsage)
			}
			script := filepath.Join(root, "scripts", "signing", "personal_team", "cli.py")
			child := exec.Command("python3", append([]string{"-I", script}, args...)...)
			child.Stdin, child.Stdout, child.Stderr = cmd.InOrStdin(), cmd.OutOrStdout(), cmd.ErrOrStderr()
			if err := child.Run(); err != nil {
				if failure, ok := err.(*exec.ExitError); ok && failure.ExitCode() >= 0 {
					os.Exit(failure.ExitCode())
				}
				fmt.Fprintln(cmd.ErrOrStderr(), "Could not start the USB bootstrap command.")
				os.Exit(1)
			}
		},
	})
}
