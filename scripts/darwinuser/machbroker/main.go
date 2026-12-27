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

func socketIdentity(path string) (dev, ino uint64, ok bool) {
	fi, err := os.Lstat(path)
	if err != nil {
		return 0, 0, false
	}
	st, ok := fi.Sys().(*syscall.Stat_t)
	if !ok {
		return 0, 0, false
	}
	return uint64(st.Dev), uint64(st.Ino), true
}

func removeOwnedSocket(path string, dev, ino uint64) {
	curDev, curIno, ok := socketIdentity(path)
	if !ok {
		return
	}
	if curDev == dev && curIno == ino {
		os.Remove(path)
	}
}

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
	if ul, ok := l.(*net.UnixListener); ok {
		ul.SetUnlinkOnClose(false)
	}
	sockDev, sockIno, hasSockID := socketIdentity(*sock)
	cleanup := func() {
		if hasSockID {
			removeOwnedSocket(*sock, sockDev, sockIno)
		}
	}
	b := NewBroker()
	if *verbose {
		b.Logf = func(f string, a ...any) { fmt.Fprintf(os.Stderr, "machbroker: "+f+"\n", a...) }
	}
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM)
	go func() { <-sig; cleanup(); l.Close() }()
	if err := b.Serve(l); err != nil {
		cleanup()
		fmt.Fprintln(os.Stderr, "machbroker:", err)
		os.Exit(1)
	}
	cleanup()
}
