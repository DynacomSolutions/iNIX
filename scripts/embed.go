// Package scripts holds the scripts that the inix command carries in its binary.
package scripts

import _ "embed"

// Mkroot is scripts/darwinuser/mkroot.py. `inix pull` runs it to patch the dyld shared caches,
// so an installed CLI needs no checkout of this repository.
//
//go:embed darwinuser/mkroot.py
var Mkroot []byte
