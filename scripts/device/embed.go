// Package deviceassets embeds the standalone device CLI helper and its pinned requirements.
package deviceassets

import _ "embed"

// CliPy contains scripts/device/cli.py.
//
//go:embed cli.py
var CliPy []byte

// RequirementsTxt contains scripts/device/requirements.txt.
//
//go:embed requirements.txt
var RequirementsTxt []byte
