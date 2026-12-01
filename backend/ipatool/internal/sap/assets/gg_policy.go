package assets

import (
	"context"
	"errors"
	"io"
	"net/http"
	"strings"
	"sync/atomic"
	"time"
)

var cacheOnly atomic.Bool

func SetCacheOnly(value bool) { cacheOnly.Store(value) }

type progressKey struct{}
type Progress struct {
	Requests int64 `json:"requests"`
	Bytes    int64 `json:"bytes"`
}

func WithProgress(ctx context.Context, fn func(Progress)) context.Context {
	return context.WithValue(ctx, progressKey{}, fn)
}

func newAssetHTTPClient(ctx context.Context) *http.Client {
	var requests, bytes atomic.Int64
	report := func() {
		if fn, ok := ctx.Value(progressKey{}).(func(Progress)); ok {
			fn(Progress{requests.Load(), bytes.Load()})
		}
	}
	check := func(req *http.Request) error {
		h := strings.ToLower(req.URL.Hostname())
		if req.URL.Scheme != "https" || req.URL.User != nil || (req.URL.Port() != "" && req.URL.Port() != "443") {
			return errors.New("asset URL rejected")
		}
		if h != "updates.cdn-apple.com" && h != "wkms-public.apple.com" && h != "fcs-keys-pub-prod.cdn-apple.com" {
			return errors.New("asset host rejected")
		}
		return nil
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.ResponseHeaderTimeout = 20 * time.Second
	return &http.Client{Timeout: 90 * time.Second, Transport: ggRoundTripFunc(func(r *http.Request) (*http.Response, error) {
		if err := check(r); err != nil {
			return nil, err
		}
		requests.Add(1)
		report()
		response, err := transport.RoundTrip(r)
		if err != nil {
			return nil, err
		}
		response.Body = &countBody{ReadCloser: response.Body, count: &bytes, report: report}
		return response, nil
	}), CheckRedirect: func(r *http.Request, via []*http.Request) error {
		if len(via) > 3 {
			return errors.New("too many asset redirects")
		}
		return check(r)
	}}
}

type ggRoundTripFunc func(*http.Request) (*http.Response, error)

func (f ggRoundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

type countBody struct {
	io.ReadCloser
	count  *atomic.Int64
	report func()
	last   time.Time
}

func (b *countBody) Read(p []byte) (int, error) {
	n, e := b.ReadCloser.Read(p)
	b.count.Add(int64(n))
	if time.Since(b.last) > time.Second {
		b.last = time.Now()
		b.report()
	}
	return n, e
}
