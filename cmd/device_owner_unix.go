//go:build unix

package cmd

import (
	"fmt"
	"os"
	"syscall"
)

var currentEUID = func() uint32 {
	return uint32(os.Geteuid())
}

func checkCacheOwnership(info os.FileInfo, path string, forbidMask os.FileMode) error {
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok {
		return fmt.Errorf("cannot verify owner of cache path: %s", path)
	}
	if euid := currentEUID(); stat.Uid != euid {
		return fmt.Errorf("cache path %s is owned by uid %d, expected %d", path, stat.Uid, euid)
	}
	if perm := info.Mode().Perm(); perm&forbidMask != 0 {
		return fmt.Errorf("cache path %s has overly permissive mode %04o (disallowed bits %04o)", path, perm, forbidMask)
	}
	return nil
}
