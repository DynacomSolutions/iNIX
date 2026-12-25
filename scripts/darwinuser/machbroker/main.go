package main

// machbroker -socket PATH [-v]: serve the dxrun processes of one simulator on the Unix socket PATH until SIGINT or SIGTERM.
// dxrun finds it through DXRUN_BROKER=PATH (scripts/darwinuser/broker.sh starts both).

import (
	"flag"
	"fmt"
	"net"
	"os"
	"os/signal"
	"syscall"
)

func main() {
	sock := flag.String("socket", "", "Unix socket path")
	verbose := flag.Bool("v", false, "log tasks to stderr")
	flag.Parse()
	if *sock == "" {
		fmt.Fprintln(os.Stderr, "usage: machbroker -socket PATH [-v]")
		os.Exit(2)
	}
	os.Remove(*sock)
	// Only this user may connect: the socket carries the Mach messages of the simulator.
	old := syscall.Umask(0o177)
	l, err := net.Listen("unix", *sock)
	syscall.Umask(old)
	if err != nil {
		fmt.Fprintln(os.Stderr, "machbroker:", err)
		os.Exit(1)
	}
	b := NewBroker()
	if *verbose {
		b.Logf = func(f string, a ...any) { fmt.Fprintf(os.Stderr, "machbroker: "+f+"\n", a...) }
	}
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM)
	go func() { <-sig; l.Close() }()
	if err := b.Serve(l); err != nil {
		fmt.Fprintln(os.Stderr, "machbroker:", err)
		os.Exit(1)
	}
	os.Remove(*sock)
}
