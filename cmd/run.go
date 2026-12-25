package cmd

import (
	"errors"
	"fmt"
	"inix/inix/internal"
	"inix/inix/internal/container"
	"io"
	"os"
	"os/exec"

	"github.com/spf13/cobra"
)

var (
	runImage      string
	runRuntime    string
	runRoot       string
	runWorkdir    string
	runPullPolicy string
	runDryRun     bool
)

var runCmd = &cobra.Command{
	Use:   "run [flags] -- <command> [args...]",
	Short: "Run an iNIX command inside the official iNIX container image",
	Long: `Runs a command inside the iNIX Docker or Podman container image with the current
workspace mounted at /workspace and the local pulled Apple root mounted at /inix-root.

Sources /inix-root/env.sh automatically before executing the requested command.`,
	Args: cobra.MinimumNArgs(1),
	Run: func(cmd *cobra.Command, args []string) {
		exitCode, err := executeRun(
			cmd.InOrStdin(),
			cmd.OutOrStdout(),
			cmd.ErrOrStderr(),
			container.RunOptions{
				Image:       runImage,
				Version:     Version,
				Runtime:     runRuntime,
				Root:        runRoot,
				Workdir:     runWorkdir,
				Pull:        runPullPolicy,
				DryRun:      runDryRun,
				Command:     args,
				Interactive: true,
				TTY:         container.IsTerminal(os.Stdin) && container.IsTerminal(os.Stdout),
			},
		)
		if err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
		}
		if exitCode != 0 {
			os.Exit(exitCode)
		}
	},
}

func executeRun(stdin io.Reader, stdout, stderr io.Writer, opts container.RunOptions) (int, error) {
	spec, err := container.BuildCommand(opts)
	if err != nil {
		if container.IsUsageError(err) {
			return internal.ExitUsage, err
		}
		return 1, err
	}

	if opts.DryRun {
		fmt.Fprintln(stdout, container.FormatShellCommand(spec.RuntimeName, spec.Args))
		return 0, nil
	}

	c := exec.Command(spec.RuntimePath, spec.Args...)
	c.Stdin = stdin
	c.Stdout = stdout
	c.Stderr = stderr

	if err := c.Run(); err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			return exitErr.ExitCode(), nil
		}
		return 1, fmt.Errorf("run %s: %w", spec.RuntimeName, err)
	}
	return 0, nil
}

func init() {
	runCmd.Flags().SetInterspersed(false)
	runCmd.Flags().StringVar(&runImage, "image", "", "container image reference (defaults to $INIX_IMAGE or ghcr.io/dynacomsolutions/inix:<version>)")
	runCmd.Flags().StringVar(&runRuntime, "runtime", "", "container runtime: docker or podman (defaults to $INIX_CONTAINER_RUNTIME or auto-detect)")
	runCmd.Flags().StringVar(&runRoot, "root", "", "local iNIX Apple root directory (defaults to $INIX_ROOT, $INIX_LOCAL_ROOT, $INIX_HOME, or $HOME/.inix)")
	runCmd.Flags().StringVar(&runWorkdir, "workdir", "", "host directory to mount at /workspace (defaults to current directory)")
	runCmd.Flags().StringVar(&runPullPolicy, "pull", "", "image pull policy passed to the runtime: always, missing, or never")
	runCmd.Flags().BoolVar(&runDryRun, "dry-run", false, "print the exact container command without executing it")
	rootCmd.AddCommand(runCmd)
}
