package emulator

import (
	"net/url"
	"testing"
)

func TestGGDownloadHostPolicy(t *testing.T) {
	for _, raw := range []string{"http://iosapps.itunes.apple.com/a", "https://evil.example/a", "https://apple.com.evil.example/a", "https://iosapps.itunes.apple.com:444/a"} {
		u, _ := url.Parse(raw)
		if allowedURL(u, false) {
			t.Fatal("allowed", raw)
		}
		if allowedURL(u, true) {
			t.Fatal("allowed authenticated request", raw)
		}
	}
	for _, raw := range []string{"https://iosapps.itunes.apple.com/a", "https://is1-ssl.mzstatic.com/a"} {
		u, _ := url.Parse(raw)
		if !allowedURL(u, false) {
			t.Fatal("rejected", raw)
		}
	}
}
