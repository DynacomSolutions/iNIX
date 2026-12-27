package main

import (
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

func waitForSocket(t *testing.T, path string) {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		if _, err := os.Lstat(path); err == nil {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("socket %s did not appear", path)
}

func TestOldBrokerDoesNotUnlinkNewerSocket(t *testing.T) {
	dir := t.TempDir()
	bin := filepath.Join(dir, "machbroker")
	build := exec.Command("go", "build", "-o", bin, ".")
	if out, err := build.CombinedOutput(); err != nil {
		t.Fatalf("go build: %v\n%s", err, out)
	}

	sock := filepath.Join(dir, "b.sock")

	oldCmd := exec.Command(bin, "-socket", "b.sock")
	oldCmd.Dir = dir
	if err := oldCmd.Start(); err != nil {
		t.Fatalf("start old broker: %v", err)
	}
	defer func() {
		if oldCmd.ProcessState == nil {
			oldCmd.Process.Kill()
			oldCmd.Wait()
		}
	}()
	waitForSocket(t, sock)
	oldDev, oldIno, ok := socketIdentity(sock)
	if !ok {
		t.Fatal("failed to stat initial socket")
	}

	newCmd := exec.Command(bin, "-socket", "b.sock")
	newCmd.Dir = dir
	if err := newCmd.Start(); err != nil {
		t.Fatalf("start new broker: %v", err)
	}
	defer func() {
		if newCmd.ProcessState == nil {
			newCmd.Process.Kill()
			newCmd.Wait()
		}
	}()

	// Wait until the socket inode changes to the new broker's socket.
	deadline := time.Now().Add(5 * time.Second)
	replaced := false
	for time.Now().Before(deadline) {
		dev, ino, ok := socketIdentity(sock)
		if ok && (dev != oldDev || ino != oldIno) {
			replaced = true
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if !replaced {
		t.Fatal("new broker did not replace socket")
	}

	// Terminate the old broker; the new broker's socket must remain intact and reachable.
	if err := oldCmd.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatalf("signal old broker: %v", err)
	}
	if err := oldCmd.Wait(); err != nil {
		t.Fatalf("old broker exited with error: %v", err)
	}

	prevWD, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Chdir(dir); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.Chdir(prevWD) })
	conn, err := net.DialTimeout("unix", "b.sock", 2*time.Second)
	if err != nil {
		t.Fatalf("new broker socket unreachable after old broker exited: %v", err)
	}
	conn.Close()

	// Terminate the new broker; it owns the socket, so it should unlink it on exit.
	if err := newCmd.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatalf("signal new broker: %v", err)
	}
	if err := newCmd.Wait(); err != nil {
		t.Fatalf("new broker exited with error: %v", err)
	}
	if _, err := os.Lstat(sock); !os.IsNotExist(err) {
		t.Fatalf("expected socket to be removed after owning broker exited, err=%v", err)
	}
}
