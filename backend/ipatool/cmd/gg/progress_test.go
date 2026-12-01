//go:build windows

package main

import (
	"github.com/schollz/progressbar/v3"
	"io"
	"testing"
)

func TestDownloadProgressNumericBounds(t *testing.T) {
	bar := progressbar.NewOptions64(10, progressbar.OptionSetWriter(io.Discard))
	if _, err := bar.Write([]byte("12345")); err != nil {
		t.Fatal(err)
	}
	state := bar.State()
	if downloadProgressEvent(int64(state.CurrentBytes), state.Max)["bytes"] != int64(5) {
		t.Fatal("download bytes not counted")
	}
	for _, pair := range [][2]int64{{-1, 10}, {11, 10}, {1 << 54, 1 << 54}} {
		if downloadProgressEvent(pair[0], pair[1]) != nil {
			t.Fatal("invalid counts accepted")
		}
	}
	event := downloadProgressEvent(5, 10)
	if event["bytes"] != int64(5) || event["total"] != int64(10) || len(event) != 3 {
		t.Fatal("unexpected event")
	}
	if downloadProgressEvent(0, -1)["total"] != int64(0) {
		t.Fatal("unknown size not normalized")
	}
}
