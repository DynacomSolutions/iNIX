//go:build unix

package cmd

import (
	"fmt"
	"os"
	"syscall"
)

func checkCacheOwnership(info os.FileInfo, path string) error {
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok {
		return fmt.Errorf("cannot verify owner of cache path: %s", path)
	}
	if euid := uint32(os.Geteuid()); stat.Uid != euid {
		return fmt.Errorf("cache path %s is owned by uid %d, expected %d", path, stat.Uid, euid)
	}
	if perm := info.Mode().Perm(); perm&0o077 != 0 {
		return fmt.Errorf("cache path %s has overly permissive mode %04o (group/other bits must be 0)", path, perm)
	}
	return nil
}
