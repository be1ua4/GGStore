package appstore

import (
	"bytes"
	"context"
	"errors"
	apphttp "github.com/majd/ipatool/v2/pkg/http"
	"io"
	nethttp "net/http"
	"regexp"
	"strings"
	"time"
)

// Public catalog traffic never shares the account cookie jar or secret headers.
type catalogTransport struct{ client *nethttp.Client }

var publicStorefrontHeader = regexp.MustCompile(`^[0-9]+[-,0-9]*$`)

func newCatalogTransport() *catalogTransport {
	return &catalogTransport{client: &nethttp.Client{Timeout: 20 * time.Second,
		CheckRedirect: func(*nethttp.Request, []*nethttp.Request) error { return nethttp.ErrUseLastResponse }}}
}
func (c *catalogTransport) Send(input apphttp.Request, body []byte) (*nethttp.Response, error) {
	if len(body) != 0 {
		return nil, errors.New("public catalog does not accept a body")
	}
	ctx := input.Context
	if ctx == nil {
		ctx = context.Background()
	}
	req, err := nethttp.NewRequestWithContext(ctx, input.Method, input.URL, nil)
	if err != nil {
		return nil, err
	}
	if value := input.Headers["X-Apple-Store-Front"]; publicStorefrontHeader.MatchString(value) {
		req.Header.Set("X-Apple-Store-Front", value)
	}
	return c.Do(req)
}
func (c *catalogTransport) Do(input *nethttp.Request) (*nethttp.Response, error) {
	if input == nil || input.Method != nethttp.MethodGet || input.URL.Scheme != "https" || input.URL.User != nil || (input.URL.Port() != "" && input.URL.Port() != "443") {
		return nil, errors.New("invalid public catalog request")
	}
	host, path := strings.ToLower(input.URL.Hostname()), input.URL.Path
	if !(host == "apps.apple.com" || host == "itunes.apple.com" && (path == "/search" || path == "/lookup" || path == "/WebObjects/MZStore.woa/wa/availableStoreFronts")) {
		return nil, errors.New("public catalog host or path is not allowed")
	}
	req, err := nethttp.NewRequestWithContext(input.Context(), nethttp.MethodGet, input.URL.String(), nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", "GG-IPA/0.10 public-catalog")
	if value := input.Header.Get("X-Apple-Store-Front"); publicStorefrontHeader.MatchString(value) {
		req.Header.Set("X-Apple-Store-Front", value)
	}
	response, err := c.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, (4<<20)+1))
	if err != nil {
		return nil, err
	}
	if len(data) > 4<<20 {
		return nil, errors.New("public catalog response exceeds limit")
	}
	response.Body = io.NopCloser(bytes.NewReader(data))
	return response, nil
}
