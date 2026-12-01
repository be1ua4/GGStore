//go:build windows

package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"github.com/majd/ipatool/v2/internal/ggsecurity"
	"path/filepath"
	"testing"
)

func TestEngineOperationsCannotOverlap(t *testing.T) {
	unlock, err := acquireEngineLock()
	if err != nil {
		t.Fatal(err)
	}
	_, err = acquireEngineLock()
	if !errors.Is(err, errEngineBusy) {
		unlock()
		t.Fatal("parallel operation was not rejected")
	}
	unlock()
	again, err := acquireEngineLock()
	if err != nil {
		t.Fatal("lock was not released")
	}
	again()
}
func TestAccountScopeBoundToExactNormalizedAccount(t *testing.T) {
	digest := sha256.Sum256([]byte("fixture@example.invalid"))
	scope := hex.EncodeToString(digest[:])
	if validateAccountScope(scope) != nil || !matchesAccountScope(scope, " Fixture@Example.Invalid ") || matchesAccountScope(scope, "other@example.invalid") {
		t.Fatal("scope mismatch")
	}
	if validateAccountScope("invalid") == nil {
		t.Fatal("invalid scope accepted")
	}
}

func TestChangedAccountRejectedBeforeStoreCommand(t *testing.T) {
	profile := t.TempDir()
	t.Setenv("LOCALAPPDATA", profile)
	storage, err := ggsecurity.Open(filepath.Join(profile, "GG IPA", "Session"))
	if err != nil {
		t.Fatal(err)
	}
	if err = storage.Set("account", []byte(`{"email":"other@example.invalid","directoryServicesIdentifier":"fixture"}`)); err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256([]byte("fixture@example.invalid"))
	err = run([]string{"--account-scope", hex.EncodeToString(digest[:]), "list-purchases", "--all"})
	if !errors.Is(err, errAccountChanged) {
		t.Fatal("mismatched account reached store command", err)
	}
}
