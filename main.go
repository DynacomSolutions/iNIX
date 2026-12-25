// Command inix builds, tests, signs and distributes Apple platform apps from Linux.
package main

import (
	"os"

	"inix/inix/cmd"
)

func main() { os.Exit(cmd.Main(os.Args[1:])) }
