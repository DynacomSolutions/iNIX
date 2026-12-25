package cmd

import (
	"context"
	"fmt"
	"inix/inix/internal"
	"inix/inix/internal/applepack"
	"io"
	"os"
	"path/filepath"
	"strings"
	"text/tabwriter"

	"github.com/spf13/cobra"
)

var (
	packOutput     string
	packXcode      string
	packSimRuntime string
	packComponents string
	packMetal      bool
	packDryRun     bool
)

var packCmd = &cobra.Command{
	Use:   "pack",
	Short: "Package Apple SDKs, Darwin root, and iOS Simulator runtime from a Mac into a portable archive",
	Long: `Run on macOS to collect Xcode SDKs, the macOS Darwin root, and an iOS Simulator runtime
into a verified .tar.gz bundle (or stream to stdout with -o - for SSH piping via 'inix pull').`,
	Args: cobra.NoArgs,
	Run: func(cmd *cobra.Command, args []string) {
		ctx, stop := interruptContext()
		defer stop()
		opts := packOptsFromFlags()
		opts.Context = ctx
		if err := runPack(cmd.OutOrStdout(), cmd.ErrOrStderr(), opts); err != nil {
			fmt.Fprintln(cmd.ErrOrStderr(), err)
			if isUsageError(err) {
				os.Exit(internal.ExitUsage)
			}
			if isInterrupted(err) {
				os.Exit(exitInterrupted)
			}
			os.Exit(1)
		}
	},
}

type packCLIOptions struct {
	Context    context.Context
	Output     string
	Xcode      string
	SimRuntime string
	Components string
	Metal      bool
	DryRun     bool
	// Optional overrides for testing.
	SystemRoot      string
	CryptexOSRoot   string
	MetalAssetsRoot string
	SimVolumesRoot  string
	RunCommand      func(name string, args ...string) ([]byte, error)
}

func packOptsFromFlags() packCLIOptions {
	return packCLIOptions{
		Output:     packOutput,
		Xcode:      packXcode,
		SimRuntime: packSimRuntime,
		Components: packComponents,
		Metal:      packMetal,
		DryRun:     packDryRun,
	}
}

func runPack(stdout, stderr io.Writer, opts packCLIOptions) error {
	comps, err := applepack.ParseComponents(opts.Components)
	if err != nil {
		return usageError{err: err}
	}
	if opts.Metal && !applepack.HasComponent(comps, applepack.ComponentMetal) {
		comps = append(comps, applepack.ComponentMetal)
	}

	packOpts := applepack.PackOptions{
		XcodePath:       opts.Xcode,
		SimRuntimePath:  opts.SimRuntime,
		Components:      comps,
		DryRun:          opts.DryRun,
		SystemRoot:      opts.SystemRoot,
		CryptexOSRoot:   opts.CryptexOSRoot,
		MetalAssetsRoot: opts.MetalAssetsRoot,
		SimVolumesRoot:  opts.SimVolumesRoot,
		RunCommand:      opts.RunCommand,
		Progress:        stderr,
	}

	plan, err := applepack.Plan(packOpts)
	if err != nil {
		return err
	}

	if len(plan.Skipped) > 0 && !opts.DryRun {
		fmt.Fprintf(stderr, "inix pack: %d symlinks point outside the bundle and are left out (list them with --dry-run)\n", len(plan.Skipped))
	}

	if opts.DryRun {
		return formatDryRunPlan(stdout, plan)
	}

	output := strings.TrimSpace(opts.Output)
	if output == "" {
		output = "inix-apple-bundle.tar.gz"
	}

	if output == "-" {
		manifest, err := applepack.PackPlanArchive(opts.Context, stdout, plan, stderr)
		if err != nil {
			return err
		}
		fmt.Fprintf(stderr, "inix pack: streamed %d files (%s) to stdout\n", len(manifest.Files), formatBytes(plan.TotalBytes))
		return nil
	}

	outDir := filepath.Dir(output)
	if err := os.MkdirAll(outDir, 0o755); err != nil {
		return fmt.Errorf("create output directory: %w", err)
	}
	f, err := os.CreateTemp(outDir, ".inix-pack-*.part")
	if err != nil {
		return fmt.Errorf("create temporary archive in %s: %w", outDir, err)
	}
	partPath := f.Name()
	committed := false
	defer func() {
		if !committed {
			_ = os.Remove(partPath)
		}
	}()
	if err := f.Chmod(0o644); err != nil {
		_ = f.Close()
		return fmt.Errorf("chmod %s: %w", partPath, err)
	}

	manifest, packErr := applepack.PackPlanArchive(opts.Context, f, plan, stderr)
	closeErr := f.Close()
	if packErr != nil {
		return packErr
	}
	if closeErr != nil {
		return fmt.Errorf("close %s: %w", partPath, closeErr)
	}
	if err := os.Rename(partPath, output); err != nil {
		return fmt.Errorf("finalize %s: %w", output, err)
	}
	committed = true

	fi, _ := os.Stat(output)
	var archiveSize int64
	if fi != nil {
		archiveSize = fi.Size()
	}
	fmt.Fprintf(stdout, "Packed %s (%d files, %s uncompressed, %s compressed)\n",
		output, len(manifest.Files), formatBytes(plan.TotalBytes), formatBytes(archiveSize))
	return nil
}

func formatDryRunPlan(w io.Writer, plan *applepack.PackPlan) error {
	fmt.Fprintf(w, "iNIX pack dry-run (components: %s)\n", strings.Join(plan.Components, ", "))
	if plan.Xcode.Path != "" {
		ver := strings.TrimSpace(plan.Xcode.ShortVersion + " " + plan.Xcode.ProductBuildVersion)
		if ver != "" {
			fmt.Fprintf(w, "Xcode: %s (%s)\n", plan.Xcode.Path, ver)
		} else {
			fmt.Fprintf(w, "Xcode: %s\n", plan.Xcode.Path)
		}
	}
	if plan.SimRuntime != "" {
		fmt.Fprintf(w, "Simulator Runtime: %s\n", plan.SimRuntime)
	}
	fmt.Fprintln(w)

	tw := tabwriter.NewWriter(w, 0, 0, 2, ' ', 0)
	fmt.Fprintln(tw, "COMPONENT\tFILES\tSIZE\tSOURCE\tARCHIVE PATH")
	for _, g := range plan.Groups {
		fmt.Fprintf(tw, "%s\t%d\t%s\t%s\t%s\n", g.Component, g.FileCount, formatBytes(g.TotalBytes), g.SourcePath, g.ArchiveDest)
	}
	if err := tw.Flush(); err != nil {
		return err
	}
	fmt.Fprintf(w, "\nTotal: %d files, %s\n", len(plan.Items), formatBytes(plan.TotalBytes))
	if len(plan.Skipped) > 0 {
		fmt.Fprintf(w, "\nLeft out: %d symlinks that point outside the bundle\n", len(plan.Skipped))
		for _, l := range plan.Skipped {
			fmt.Fprintf(w, "  %s -> %s\n", l.ArchivePath, l.Target)
		}
	}
	return nil
}

func formatBytes(n int64) string {
	const (
		kb = 1024
		mb = 1024 * kb
		gb = 1024 * mb
	)
	switch {
	case n >= gb:
		return fmt.Sprintf("%.2f GiB", float64(n)/float64(gb))
	case n >= mb:
		return fmt.Sprintf("%.2f MiB", float64(n)/float64(mb))
	case n >= kb:
		return fmt.Sprintf("%.1f KiB", float64(n)/float64(kb))
	default:
		return fmt.Sprintf("%d B", n)
	}
}

type usageError struct {
	err error
}

func (u usageError) Error() string { return u.err.Error() }
func (u usageError) Unwrap() error { return u.err }

func isUsageError(err error) bool {
	_, ok := err.(usageError)
	return ok
}

func init() {
	packCmd.Flags().StringVarP(&packOutput, "output", "o", "inix-apple-bundle.tar.gz", "output archive path (use '-' to stream .tar.gz to stdout)")
	packCmd.Flags().StringVar(&packXcode, "xcode", "", "path to Xcode.app (defaults to xcode-select -p or /Applications/Xcode.app)")
	packCmd.Flags().StringVar(&packSimRuntime, "sim-runtime", "", "override path to iOS Simulator RuntimeRoot or .simruntime")
	packCmd.Flags().StringVar(&packComponents, "components", strings.Join(applepack.DefaultComponents, ","), "comma-separated components to pack: sdks, dxroot, simroot, metal")
	packCmd.Flags().BoolVar(&packMetal, "metal", false, "include optional Metal toolchain assets in the bundle")
	packCmd.Flags().BoolVar(&packDryRun, "dry-run", false, "list resolved source paths and sizes without writing an archive")
	rootCmd.AddCommand(packCmd)
}
