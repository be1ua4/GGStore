//go:build windows

package main

import (
	"context"
	"github.com/schollz/progressbar/v3"
	"time"
)

// Only numeric byte counts leave the download process: no URLs or headers.
func downloadProgressEvent(current, total int64) map[string]any {
	if current < 0 || current > 1<<53 || total > 1<<53 {
		return nil
	}
	if total < 0 {
		total = 0
	}
	if total > 0 && current > total {
		return nil
	}
	return map[string]any{"stage": "download_progress", "bytes": current, "total": total}
}

func reportDownloadProgress(ctx context.Context, bar *progressbar.ProgressBar) func() {
	stop, done := make(chan struct{}), make(chan struct{})
	send := func() {
		s := bar.State()
		if event := downloadProgressEvent(int64(s.CurrentBytes), s.Max); event != nil {
			emit(event)
		}
	}
	go func() {
		defer close(done)
		ticker := time.NewTicker(400 * time.Millisecond)
		defer ticker.Stop()
		for {
			select {
			case <-ticker.C:
				send()
			case <-stop:
				send()
				return
			case <-ctx.Done():
				return
			}
		}
	}()
	return func() { close(stop); <-done }
}
