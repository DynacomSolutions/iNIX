//go:build unix

package cmd

import (
	"os"
	"strings"
	"testing"
)

func TestDeviceEmbeddedRejectsUIDMismatch(t *testing.T) {
	orig := currentEUID
	t.Cleanup(func() { currentEUID = orig })
	currentEUID = func() uint32 {
		return uint32(os.Geteuid()) + 1
	}

	dir := t.TempDir()
	info, err := os.Lstat(dir)
	if err != nil {
		t.Fatal(err)
	}
	if err := checkCacheOwnership(info, dir, 0o077); err == nil || !strings.Contains(err.Error(), "owned by uid") {
		t.Fatalf("expected uid mismatch error, got: %v", err)
	}
}
