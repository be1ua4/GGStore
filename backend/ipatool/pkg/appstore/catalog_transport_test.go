package appstore

import (
	"io"
	nethttp "net/http"
	"strings"
	"testing"
)

type catalogRoundTrip func(*nethttp.Request) (*nethttp.Response, error)

func (f catalogRoundTrip) RoundTrip(req *nethttp.Request) (*nethttp.Response, error) { return f(req) }

func TestPublicCatalogStripsAccountHeadersAndBlocksRedirects(t *testing.T) {
	transport := newCatalogTransport()
	calls := 0
	transport.client.Transport = catalogRoundTrip(func(req *nethttp.Request) (*nethttp.Response, error) {
		calls++
		for _, name := range []string{"Cookie", "Authorization", "X-Dsid", "X-Token"} {
			if req.Header.Get(name) != "" {
				t.Fatal("account data sent to public catalog")
			}
		}
		if req.Header.Get("X-Apple-Store-Front") != "143469-2,29" {
			t.Fatal("missing region hint")
		}
		return &nethttp.Response{StatusCode: 302, Header: nethttp.Header{"Location": []string{"https://example.invalid/"}}, Body: io.NopCloser(strings.NewReader("")), Request: req}, nil
	})
	req, _ := nethttp.NewRequest("GET", "https://itunes.apple.com/search?term=test", nil)
	req.Header.Set("Cookie", "synthetic-secret")
	req.Header.Set("X-Dsid", "synthetic-secret")
	req.Header.Set("X-Apple-Store-Front", "143469-2,29")
	response, err := transport.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if calls != 1 || response.StatusCode != 302 {
		t.Fatal("public redirect followed")
	}
}

func TestPublicCatalogRejectsOtherDestinations(t *testing.T) {
	transport := newCatalogTransport()
	for _, url := range []string{"http://itunes.apple.com/search", "https://example.invalid/search", "https://u:p@itunes.apple.com/search", "https://itunes.apple.com:444/search", "https://itunes.apple.com/private"} {
		req, _ := nethttp.NewRequest("GET", url, nil)
		if _, err := transport.Do(req); err == nil {
			t.Fatal("unexpected destination accepted")
		}
	}
}
