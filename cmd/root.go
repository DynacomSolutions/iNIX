// Package cmd holds the subcommands of the inix command line.
package cmd

import (
	"github.com/spf13/cobra"

	"inix/inix/internal"
)

const (
	rootSummary = "Linux build, test, simulator, and distribution CLI for Apple platforms"
	rootDetails = `iNIX builds, tests, signs, simulates, and distributes Apple platform apps
(iOS, macOS, tvOS, watchOS, and visionOS) natively from Linux.`
)

// rootCmd is the parent of every subcommand. Each subcommand adds itself in its own file.
var rootCmd = &cobra.Command{Use: "inix", Short: rootSummary, Long: rootDetails}

// Main runs the command line args and returns the exit status of the process. Cobra has already
// printed any error it returns, and that error is always about flags or arguments: the subcommands
// end the process with their own status.
func Main(args []string) int {
	rootCmd.SetArgs(args)
	if err := rootCmd.Execute(); err != nil {
		return internal.ExitUsage
	}
	return 0
}
