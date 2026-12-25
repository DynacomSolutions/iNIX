package cmd

import "github.com/spf13/cobra"

const buildDetails = `With --request FILE (a build-request-v1 document) the build runs on Linux with no SSH and no Mac.
For any .xcodeproj or .xcworkspace the request names a scheme or a target, a platform and a configuration; the build runs
ingest, plan, to_pif.py, swbuild in an unprivileged no-network sandbox, then signing (scripts/xcodeproj-ingest/build_project.py).
A scheme may be a project's shared scheme or the workspace's own; its build pre- and post-actions run in the same sandbox.
The Xcode it reproduces (26 or 27) is the one of xcode_version_plist; swift_sdks and developer_dir must hold that Xcode's SDKs.`

func init() {
	c := &cobra.Command{
		Use:   "build --request FILE",
		Short: "Build, package and sign an app on Linux from a build-request-v1 document",
		Long:  buildDetails,
		Args:  cobra.NoArgs,
	}
	c.Run = func(c *cobra.Command, _ []string) { runStage("build", c) }
	addStageFlags(c)
	rootCmd.AddCommand(c)
}
