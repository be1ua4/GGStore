//go:build !ios

package unicorn

import (
	"errors"
	"net/http"
	"net/url"
	"strings"
	"time"
)

func allowedArtifactURL(u *url.URL) bool {
	if u == nil || u.Scheme != "https" || u.User != nil || u.Fragment != "" || (u.Port() != "" && u.Port() != "443") {
		return false
	}
	switch strings.ToLower(u.Hostname()) {
	case "files.pythonhosted.org", "mirror.msys2.org", "release-assets.githubusercontent.com", "objects.githubusercontent.com":
		return true
	case "github.com":
		return u.Path == "/unicorn-engine/unicorn/releases/download/2.1.4/windows-mingw64-shared.7z"
	}
	return false
}

type artifactTransport struct{ base http.RoundTripper }

func (t artifactTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	if !allowedArtifactURL(r.URL) {
		return nil, errors.New("runtime artifact URL rejected")
	}
	return t.base.RoundTrip(r)
}
func newArtifactHTTPClient() *http.Client {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.ResponseHeaderTimeout = 20 * time.Second
	return &http.Client{Timeout: 2 * time.Minute, Transport: artifactTransport{transport},
		CheckRedirect: func(r *http.Request, via []*http.Request) error {
			if len(via) > 3 || !allowedArtifactURL(r.URL) {
				return errors.New("runtime artifact redirect rejected")
			}
			return nil
		}}
}
