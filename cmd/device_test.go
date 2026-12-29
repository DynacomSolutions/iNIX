package cmd

import (
	"os"
	"strings"
	"testing"
)

func TestDeviceSubcommandsForwardArgumentsToIsolatedHelper(t *testing.T) {
	repo := t.TempDir()
	writePythonTool(t, repo, "scripts/device/cli.py")
	env := append(os.Environ(), "INIX_REPO="+repo)

	cases := []struct {
		args []string
		want string
	}{
		{
			args: []string{"list", "--json"},
			want: "list|--json",
		},
		{
			args: []string{"reveal-developer-mode", "--host", "100.64.0.10", "--pairing", "/path/device.mobiledevicepairing"},
			want: "reveal-developer-mode|--host|100.64.0.10|--pairing|/path/device.mobiledevicepairing",
		},
		{
			args: []string{"pair", "--udid", "00008110-00123456789ABCDE", "--output", "device.mobiledevicepairing", "--enable-wifi"},
			want: "pair|--udid|00008110-00123456789ABCDE|--output|device.mobiledevicepairing|--enable-wifi",
		},
		{
			args: []string{"enable-wifi", "--udid", "00008110-00123456789ABCDE"},
			want: "enable-wifi|--udid|00008110-00123456789ABCDE",
		},
		{
			args: []string{"install", "--ipa", "My App.ipa", "--host", "192.168.1.50", "--pairing", "device.mobiledevicepairing"},
			want: "install|--ipa|My App.ipa|--host|192.168.1.50|--pairing|device.mobiledevicepairing",
		},
		{
			args: []string{"status", "--udid", "00008110-00123456789ABCDE", "--json"},
			want: "status|--udid|00008110-00123456789ABCDE|--json",
		},
	}

	for _, tc := range cases {
		code, out, stderr := runCLIWithEnv(t, env, append([]string{"device"}, tc.args...)...)
		if code != 0 || !strings.Contains(out, "ARGS="+tc.want) {
			t.Fatalf("device %v: code=%d out=%q stderr=%q", tc.args, code, out, stderr)
		}
	}
}

func TestDeviceHelpListsSubcommands(t *testing.T) {
	code, out, stderr := runCLIWithEnv(t, os.Environ(), "device", "--help")
	if code != 0 {
		t.Fatalf("device --help: code=%d stderr=%q", code, stderr)
	}
	for _, want := range []string{
		"list",
		"reveal-developer-mode",
		"pair",
		"enable-wifi",
		"install",
		"status",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("device --help missing subcommand %q in output:\n%s", want, out)
		}
	}
}
