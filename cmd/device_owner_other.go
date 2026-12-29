//go:build !unix

package cmd

import "os"

func checkCacheOwnership(os.FileInfo, string, os.FileMode) error {
	return nil
}
