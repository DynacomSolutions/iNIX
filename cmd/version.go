package cmd

import (
	"encoding/json"
	"fmt"

	"github.com/spf13/cobra"
)

// Build-time version metadata injected via -ldflags:
//
//	-X inix/inix/cmd.Version=v1.2.3
//	-X inix/inix/cmd.Commit=<git-sha>
//	-X inix/inix/cmd.BuildDate=<rfc3339-utc>
var (
	Version   = "dev"
	Commit    = "unknown"
	BuildDate = "unknown"
)

type versionInfo struct {
	Version   string `json:"version"`
	Commit    string `json:"commit"`
	BuildDate string `json:"build_date"`
}

var versionJSON bool

var versionCmd = &cobra.Command{
	Use:   "version",
	Short: "Print iNIX CLI version, commit, and build date",
	Args:  cobra.NoArgs,
	RunE: func(cmd *cobra.Command, args []string) error {
		info := versionInfo{
			Version:   Version,
			Commit:    Commit,
			BuildDate: BuildDate,
		}
		if versionJSON {
			b, err := json.MarshalIndent(info, "", "  ")
			if err != nil {
				return err
			}
			fmt.Fprintln(cmd.OutOrStdout(), string(b))
			return nil
		}
		fmt.Fprintf(cmd.OutOrStdout(), "inix %s (commit %s, built %s)\n", info.Version, info.Commit, info.BuildDate)
		return nil
	},
}

func init() {
	versionCmd.Flags().BoolVar(&versionJSON, "json", false, "output version information as JSON")
	rootCmd.AddCommand(versionCmd)
}
