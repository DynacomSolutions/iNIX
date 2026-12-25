package cmd

import (
	"encoding/json"
	"fmt"
	"inix/inix/internal"
	"os"

	"github.com/spf13/cobra"
)

// runStage runs one stage from --request, prints the result document on stdout (and to --out), and exits 0, 1 or 2.
func runStage(stage string, cmd *cobra.Command) {
	req, _ := cmd.Flags().GetString("request")
	var res internal.StageResult
	if req == "" {
		res = internal.StageResult{Stage: stage, Code: internal.ExitUsage, Message: "--request FILE is required"}
	} else {
		res = internal.RunStage(stage, req)
	}
	b, _ := json.MarshalIndent(res, "", "  ")
	fmt.Println(string(b))
	if out, _ := cmd.Flags().GetString("out"); out != "" {
		if err := os.WriteFile(out, append(b, '\n'), 0o644); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(internal.ExitUsage)
		}
	}
	os.Exit(res.Code)
}

func init() {
	for _, name := range internal.StageNames {
		if name == "build" {
			continue // defined in build.go
		}
		stage := name
		c := &cobra.Command{
			Use:   stage + " --request FILE",
			Short: fmt.Sprintf("Run the %s stage from a %s-request-v1 document (exit 0 ok, 1 stage failure, 2 usage)", stage, stage),
			Args:  cobra.NoArgs,
			Run:   func(cmd *cobra.Command, args []string) { runStage(stage, cmd) },
		}
		addStageFlags(c)
		rootCmd.AddCommand(c)
	}
}

func addStageFlags(c *cobra.Command) {
	c.Flags().String("request", "", "stage request JSON (schemas/<stage>-request-v1.schema.json)")
	c.Flags().String("out", "", "also write the result document to this file")
}
