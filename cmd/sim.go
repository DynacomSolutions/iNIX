package cmd

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"

	"github.com/spf13/cobra"

	"inix/inix/internal"
)

// simScript boots a watchOS or visionOS simulator device under dxrun. The CI lane runs the same script.
const simScript = "scripts/darwinuser/simdevice.sh"

// simPlatforms are the platforms simScript knows. iOS and tvOS devices have sim-launch and xcuitest_run.py.
var simPlatforms = map[string]bool{"watchos": true, "visionos": true}

const simEnvironment = `
INIX_SIM_RUNTIME names the platform's simulator runtime: a folder with RuntimeRoot/ and Developer/, or a .simruntime bundle.
INIX_CLANG, INIX_SDK_IPHONESIMULATOR, DXROOT, DXRUN and INIX_MACHBROKER come from the env.sh of the pulled Apple root.
The first run builds the device stand-ins for the platform and keeps them in $INIX_HOME/simkit.`

var simCmd = &cobra.Command{
	Use:   "sim",
	Short: "Run and test watchOS and visionOS apps in Apple's simulator runtime on Linux",
	Long:  "Boots a fresh watchOS or visionOS simulator device under dxrun, up to the platform's own shell (Carousel or SurfBoard).\n" + simEnvironment,
}

func newSimAction(action, use, short, details, example string) *cobra.Command {
	return &cobra.Command{
		Use:                action + " " + use,
		Short:              short,
		Long:               details + "\n" + simEnvironment,
		Example:            example,
		DisableFlagParsing: true, // the options belong to sim-launch or xcuitest_run.py, which check them
		Run: func(c *cobra.Command, args []string) {
			if len(args) > 0 && (args[0] == "-h" || args[0] == "--help") {
				_ = c.Help()
				return
			}
			code, err := runSim(c, action, args)
			if err != nil {
				fmt.Fprintln(c.ErrOrStderr(), "inix sim:", err)
			}
			if code != 0 {
				os.Exit(code)
			}
		},
	}
}

// runSim runs simScript and returns its exit status.
func runSim(c *cobra.Command, action string, args []string) (int, error) {
	if len(args) == 0 || !simPlatforms[args[0]] {
		return internal.ExitUsage, errors.New("name the platform first: watchos or visionos")
	}
	if len(args) == 1 {
		return internal.ExitUsage, fmt.Errorf("%s %s needs an app (see inix sim %s --help)", action, args[0], action)
	}
	repo, err := internal.RepoRoot()
	if err != nil {
		return internal.ExitUsage, err
	}
	p := exec.Command("bash", append([]string{filepath.Join(repo, simScript), action}, args...)...)
	p.Stdin, p.Stdout, p.Stderr = c.InOrStdin(), c.OutOrStdout(), c.ErrOrStderr()
	if err := p.Run(); err != nil {
		var ee *exec.ExitError
		if errors.As(err, &ee) && ee.ExitCode() > 0 {
			return ee.ExitCode(), nil
		}
		return internal.ExitFail, err
	}
	return 0, nil
}

func init() {
	simCmd.AddCommand(
		newSimAction("run", "watchos|visionos [sim-launch options] APP.app",
			"Install an app, open it through the system shell and check that it stays alive",
			"Installs APP.app through installd, opens it through the system shell and ends it after the --alive window.\n"+
				"--screenshot FILE.png keeps the device's screen. Exit 0: the app ran for the whole window. All options of sim-launch work.",
			"  inix sim run watchos --alive 60 --screenshot watch.png WatchApp.app\n  inix sim run visionos --alive 60 VisionApp.app"),
		newSimAction("test", "watchos|visionos [xcuitest_run.py options] --host-app APP.app --xctest UITESTS.xctest --work DIR",
			"Run an XCUITest bundle against an app",
			"Runs the UI tests of an .xctest bundle with Apple's testmanagerd and XCTRunner. The runtime folder must have the platform's\n"+
				"test frameworks in Developer/, or give --platform-dev DIR. Exit 0: at least one test ran and none failed.",
			"  inix sim test watchos --host-app WatchApp.app --xctest WatchAppUITests.xctest --work out"),
	)
	rootCmd.AddCommand(simCmd)
}
