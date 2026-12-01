//go:build windows

package main

import (
	"context"
	"errors"
	"strings"
	"testing"
)

func TestPublicErrorCannotLeakSignedURLOrSecret(t *testing.T) {
	code, message := publicError(errors.New("GET https://example.com/?token=fixture-secret cookie=fixture-secret password=fixture-secret"))
	if code != "operation_failed" || strings.Contains(message, "fixture-secret") || strings.Contains(message, "https://") {
		t.Fatal("untrusted error leaked")
	}
}
func TestTimeoutIsActionable(t *testing.T) {
	code, _ := publicError(context.DeadlineExceeded)
	if code != "timeout" {
		t.Fatal(code)
	}
}
func TestSupportedPlatformsOnly(t *testing.T) {
	for _, p := range []string{"macos", "appletv", "https://evil.example", ""} {
		if _, err := parsePlatform(p); err == nil {
			t.Fatal("accepted", p)
		}
	}
}
