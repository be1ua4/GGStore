//go:build !ios

package unicorn

import (
	"net/url"
	"testing"
)

func TestArtifactHTTPPolicy(t *testing.T) {
	for _, raw := range []string{"http://files.pythonhosted.org/a", "https://files.pythonhosted.org.evil.invalid/a", "https://user:pass@files.pythonhosted.org/a", "https://github.com/other/project/a", "https://release-assets.githubusercontent.com:8443/a", "https://evil.invalid/a"} {
		u, _ := url.Parse(raw)
		if allowedArtifactURL(u) {
			t.Fatal("unexpected allowed artifact URL")
		}
	}
	for _, raw := range []string{"https://files.pythonhosted.org/packages/a", "https://release-assets.githubusercontent.com/github-production-release-asset/a?signature=synthetic", "https://github.com/unicorn-engine/unicorn/releases/download/2.1.4/windows-mingw64-shared.7z"} {
		u, _ := url.Parse(raw)
		if !allowedArtifactURL(u) {
			t.Fatal("expected allowed artifact URL")
		}
	}
}
