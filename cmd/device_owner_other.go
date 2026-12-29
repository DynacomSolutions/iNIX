//go:build !unix

package cmd

import "os"

func checkCacheOwnership(os.FileInfo, string) error {
	return nil
}
