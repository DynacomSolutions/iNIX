package cmd

import (
	"fmt"
	"inix/inix/internal"
	"os"

	"github.com/spf13/cobra"
)

var (
	doctorRoot      string
	doctorJSON      bool
	doctorComponent string
	doctorMode      string
)

var doctorCmd = &cobra.Command{
	Use:   "doctor",
	Short: "Check local iNIX toolchains, Apple SDKs, Darwin root, and simulator runtime",
	Args:  cobra.NoArgs,
	Run: func(cmd *cobra.Command, args []string) {
		rep, err := internal.RunDoctor(internal.DoctorOptions{
			Root:      doctorRoot,
			Component: doctorComponent,
			Mode:      doctorMode,
		})
		if err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
			os.Exit(internal.ExitUsage)
		}

		if doctorJSON {
			if err := internal.FormatDoctorJSON(cmd.OutOrStdout(), rep); err != nil {
				fmt.Fprintln(cmd.ErrOrStderr(), err)
				os.Exit(1)
			}
		} else {
			if err := internal.FormatDoctorTable(cmd.OutOrStdout(), rep); err != nil {
				fmt.Fprintln(cmd.ErrOrStderr(), err)
				os.Exit(1)
			}
		}

		if !rep.OK {
			os.Exit(1)
		}
	},
}

func init() {
	doctorCmd.Flags().StringVar(&doctorRoot, "root", "", "local iNIX installation root (defaults to $INIX_ROOT, $INIX_LOCAL_ROOT, $INIX_HOME, or $HOME/.inix)")
	doctorCmd.Flags().BoolVar(&doctorJSON, "json", false, "output doctor report as JSON")
	doctorCmd.Flags().StringVar(&doctorComponent, "component", "all", "component scope to check: all, swift, dxrun, launchd, or metal")
	doctorCmd.Flags().StringVar(&doctorMode, "mode", internal.DoctorModeAuto, "inspection mode: auto, container, or native")
	rootCmd.AddCommand(doctorCmd)
}
