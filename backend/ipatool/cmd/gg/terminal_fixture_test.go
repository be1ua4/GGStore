//go:build windows

package main

import (
	"os"
	"testing"
)

// Invoked through a real Windows pseudoterminal by tools/verify_terminal.py.
// This fixture has no Apple requests and does not print the supplied secrets.
func TestGGInteractivePromptFixture(t *testing.T) {
	if os.Getenv("GG_TERMINAL_FIXTURE") != "1" {
		t.Skip("explicit fixture only")
	}
	for _, input := range []struct {
		prompt   string
		masked   bool
		expected string
	}{
		{"enter Apple ID (email address or phone number): ", false, "fixture@example.com"},
		{"enter password: ", true, "fixture-secret-password"},
		{"enter 2FA code: ", true, "123456"},
		{"enter verification action: ", true, `{"action":"verify","code":"654321"}`},
	} {
		value, err := readSecret(input.prompt, input.masked)
		if err != nil {
			t.Fatal("terminal read failed")
		}
		if value != input.expected {
			t.Fatal("terminal fixture input mismatch")
		}
	}
	emit(map[string]any{"success": true})
}
