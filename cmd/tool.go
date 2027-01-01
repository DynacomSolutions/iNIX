package cmd

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"

	"github.com/spf13/cobra"

	"inix/inix/internal"
	"inix/inix/internal/coremltool"
	"inix/inix/internal/ibtool"
	"inix/inix/internal/metaltool"
	"inix/inix/internal/scntool"
)

var toolCmd = &cobra.Command{
	Use:   "tool",
	Short: "Run native iNIX Apple resource tool replacements",
}

var scntoolCmd = &cobra.Command{
	Use:   "scntool",
	Short: "Compile a COLLADA (.dae) scene into a SceneKit (.scn) archive",
	RunE: func(cmd *cobra.Command, args []string) error {
		inPath, _ := cmd.Flags().GetString("convert")
		format, _ := cmd.Flags().GetString("format")
		outPath, _ := cmd.Flags().GetString("output")
		xcodeVer, _ := cmd.Flags().GetString("xcode")
		if err := scntool.Compile(scntool.CompileOptions{
			InputPath:  inPath,
			OutputPath: outPath,
			Format:     format,
			XcodeVer:   xcodeVer,
		}); err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
			os.Exit(internal.ExitFail)
		}
		return nil
	},
}

var ibtoolCmd = &cobra.Command{
	Use:   "ibtool [flags] <input.xib>",
	Short: "Compile a macOS menu/window Interface Builder (.xib) document into a NIBArchive (.nib)",
	Long:  "Compile a macOS AppKit menu or window Interface Builder (.xib) document into a NIBArchive v1.10 (.nib) archive. Direct top-level <customView> XIBs and unsupported XML elements/attributes are rejected explicitly.",
	Args:  cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		outPath, _ := cmd.Flags().GetString("compile")
		minTarget, _ := cmd.Flags().GetString("minimum-deployment-target")
		if err := ibtool.Compile(ibtool.CompileOptions{
			InputPath:               args[0],
			OutputPath:              outPath,
			MinimumDeploymentTarget: minTarget,
		}); err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
			os.Exit(internal.ExitFail)
		}
		return nil
	},
}

var metalCmd = &cobra.Command{
	Use:   "metal",
	Short: "Compile Metal shaders (.metal) into Metal libraries (.metallib)",
}

var metalCompileCmd = &cobra.Command{
	Use:   "compile <input.metal> <output.metallib>",
	Short: "Compile a Metal shader source file to a .metallib container",
	Args:  cobra.ExactArgs(2),
	RunE: func(cmd *cobra.Command, args []string) error {
		target, _ := cmd.Flags().GetString("target")
		osVer, _ := cmd.Flags().GetString("os-version")
		if err := metaltool.Compile(metaltool.CompileOptions{
			InputPath:  args[0],
			OutputPath: args[1],
			Target:     target,
			OSVersion:  osVer,
		}); err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
			os.Exit(internal.ExitFail)
		}
		return nil
	},
}

var coremlcCmd = &cobra.Command{
	Use:   "coremlc <input.mlmodel|.mlpackage> <output-dir>",
	Short: "Compile a Core ML model (.mlmodel or .mlpackage) into a .mlmodelc bundle",
	Args:  cobra.ExactArgs(2),
	RunE: func(cmd *cobra.Command, args []string) error {
		xcodeVer, _ := cmd.Flags().GetString("xcode")
		if err := coremltool.Compile(coremltool.CompileOptions{
			InputPath: args[0],
			OutputDir: args[1],
			XcodeVer:  xcodeVer,
		}); err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
			os.Exit(internal.ExitFail)
		}
		return nil
	},
}

func init() {
	scntoolCmd.Flags().String("convert", "", "input COLLADA (.dae) file")
	scntoolCmd.Flags().String("format", "scn", "output format (scn)")
	scntoolCmd.Flags().String("output", "", "output SceneKit (.scn) file")
	scntoolCmd.Flags().String("xcode", "27.3", "target Xcode SceneKit schema version (27.3)")
	ibtoolCmd.Flags().String("compile", "", "output NIBArchive (.nib) file")
	ibtoolCmd.Flags().String("minimum-deployment-target", "", "minimum macOS deployment target")
	metalCompileCmd.Flags().String("target", "macosx", "target Metal platform (e.g. macosx, macosx27, macosx27.3)")
	metalCompileCmd.Flags().String("os-version", "", "optional minimum OS version override")
	coremlcCmd.Flags().String("xcode", "", "target Xcode Core ML version (26 or 27; defaults to INIX_COREML_XCODE)")
	metalCmd.AddCommand(metalCompileCmd)
	toolCmd.AddCommand(scntoolCmd, ibtoolCmd, metalCmd, coremlcCmd)
	rootCmd.AddCommand(toolCmd)
}

// runPythonTool executes a repository helper with Python isolated mode. The
// helper owns its argument contract and exit status, so Cobra only reports
// process-start failures here.
func runPythonTool(stdin io.Reader, stdout, stderr io.Writer, relative string, args []string) (int, error) {
	repo, err := internal.RepoRoot()
	if err != nil {
		return internal.ExitUsage, err
	}
	command := exec.Command("python3", append([]string{"-I", filepath.Join(repo, relative)}, args...)...)
	command.Stdin, command.Stdout, command.Stderr = stdin, stdout, stderr
	if err := command.Run(); err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			return exitErr.ExitCode(), nil
		}
		return internal.ExitFail, fmt.Errorf("run %s: %w", relative, err)
	}
	return 0, nil
}
