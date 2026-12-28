package cmd

import (
	"fmt"
	"os"

	"github.com/spf13/cobra"
)

const previewDetails = `Discovers SwiftUI #Preview and PreviewProvider declarations without opening Xcode's canvas.
The helper emits a stable PreviewHarness.swift manifest and a placeholder PNG unless an external SwiftUI renderer
is supplied via INIX_PREVIEW_RENDERER or --renderer with {output}, {work}, {platform}, {device}, {project}
and {scheme} substitutions. Pass --watch to rerender after source changes.

Options are --project, --scheme, --platform, --device, --output, --work, --renderer, --width, --height,
--watch, --interval and --list. Use --self-test for the offline discovery and PNG checks.`

var previewCmd = &cobra.Command{
	Use:                "preview [options] SOURCES...",
	Short:              "Discover and render SwiftUI previews without the Xcode canvas",
	Long:               previewDetails,
	DisableFlagParsing: true,
	Run: func(c *cobra.Command, args []string) {
		if len(args) > 0 && (args[0] == "-h" || args[0] == "--help") {
			_ = c.Help()
			return
		}
		code, err := runPythonTool(c.InOrStdin(), c.OutOrStdout(), c.ErrOrStderr(), "scripts/preview/preview.py", args)
		if err != nil {
			fmt.Fprintln(c.ErrOrStderr(), "inix preview:", err)
		}
		if code != 0 {
			os.Exit(code)
		}
	},
}

func init() { rootCmd.AddCommand(previewCmd) }
