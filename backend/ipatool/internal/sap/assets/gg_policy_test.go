package assets

import (
	"context"
	"net/http"
	"os"
	"testing"
	"time"
)

func TestAssetPolicyRejectsUntrustedHostsBeforeNetwork(t *testing.T) {
	client := newAssetHTTPClient(context.Background())
	if client.Timeout <= 0 || client.Timeout > 2*time.Minute {
		t.Fatal("missing request timeout")
	}
	for _, raw := range []string{"http://updates.cdn-apple.com/a", "https://evil.example/a", "https://updates.cdn-apple.com.evil.example/a", "https://user@updates.cdn-apple.com/a", "https://updates.cdn-apple.com:444/a"} {
		req, _ := http.NewRequest("GET", raw, nil)
		if _, err := client.Transport.RoundTrip(req); err == nil {
			t.Fatal("untrusted request accepted", raw)
		}
	}
}

func TestGGPrepareAppleIntegration(t *testing.T) {
	if os.Getenv("GG_LIVE_COMPONENT_TEST") != "1" {
		t.Skip("explicit credential-free network test only")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	_, err := Load(ctx)
	if err != nil {
		t.Fatal(err)
	}
}
