package cmd

import (
	"errors"
	"fmt"
	"io"
	"os/exec"
	"path/filepath"

	"inix/inix/internal"
)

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
