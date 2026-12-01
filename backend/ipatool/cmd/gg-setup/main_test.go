//go:build windows

package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func buildTestInstallerFixture(t *testing.T, zipEntries map[string][]byte) (string, int64, string) {
	t.Helper()
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for name, content := range zipEntries {
		w, err := zw.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := w.Write(content); err != nil {
			t.Fatal(err)
		}
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	payload := buf.Bytes()
	sum := sha256.Sum256(payload)
	stub := []byte("MZ-STUB-HEADER")
	exe := filepath.Join(t.TempDir(), "setup-fixture.exe")
	if err := os.WriteFile(exe, append(stub, payload...), 0644); err != nil {
		t.Fatal(err)
	}
	return exe, int64(len(payload)), hex.EncodeToString(sum[:])
}

func TestExtractVerifiedPayloadChecksHashProvenanceAndZipSlip(t *testing.T) {
	exeBytes := []byte("MZ-APP")
	exeSum := sha256.Sum256(exeBytes)
	provBytes, _ := json.Marshal(provenanceFile{Files: map[string]string{
		"GGStore.exe": hex.EncodeToString(exeSum[:]),
	}})
	exePath, size, digest := buildTestInstallerFixture(t, map[string][]byte{
		"GGStore/GGStore.exe":            exeBytes,
		"GGStore/BUILD-PROVENANCE.json":  provBytes,
	})

	stage := filepath.Join(t.TempDir(), "stage")
	if err := extractVerifiedPayload(exePath, size, digest, stage, nil); err != nil {
		t.Fatalf("valid fixture failed: %v", err)
	}
	got, err := os.ReadFile(filepath.Join(stage, "GGStore.exe"))
	if err != nil || !bytes.Equal(got, exeBytes) {
		t.Fatalf("extracted exe mismatch: %v", err)
	}

	if err := extractVerifiedPayload(exePath, size, "0000000000000000000000000000000000000000000000000000000000000000", filepath.Join(t.TempDir(), "bad-hash"), nil); err == nil {
		t.Fatal("mismatched hash accepted")
	}

	slipExe, slipSize, slipDigest := buildTestInstallerFixture(t, map[string][]byte{
		"GGStore/../evil.txt":           []byte("bad"),
		"GGStore/GGStore.exe":           exeBytes,
		"GGStore/BUILD-PROVENANCE.json": provBytes,
	})
	if err := extractVerifiedPayload(slipExe, slipSize, slipDigest, filepath.Join(t.TempDir(), "slip"), nil); err == nil {
		t.Fatal("zip slip accepted")
	}

	tamperExe, tamperSize, tamperDigest := buildTestInstallerFixture(t, map[string][]byte{
		"GGStore/GGStore.exe":           []byte("TAMPERED"),
		"GGStore/BUILD-PROVENANCE.json": provBytes,
	})
	if err := extractVerifiedPayload(tamperExe, tamperSize, tamperDigest, filepath.Join(t.TempDir(), "tamper"), nil); err == nil {
		t.Fatal("tampered provenance file accepted")
	}
}

func TestSwapInstallDirPreservesSiblingSession(t *testing.T) {
	base := t.TempDir()
	appDir := filepath.Join(base, "App")
	sessionDir := filepath.Join(base, "Session")
	stageDir := filepath.Join(base, "Stage")
	if err := os.MkdirAll(appDir, 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(sessionDir, 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(stageDir, 0755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(appDir, "GGStore.exe"), []byte("old"), 0644)
	_ = os.WriteFile(filepath.Join(sessionDir, "session.dpapi"), []byte("keep"), 0644)
	_ = os.WriteFile(filepath.Join(stageDir, "GGStore.exe"), []byte("new"), 0644)

	if err := swapInstallDir(stageDir, appDir); err != nil {
		t.Fatal(err)
	}
	gotApp, _ := os.ReadFile(filepath.Join(appDir, "GGStore.exe"))
	gotSession, _ := os.ReadFile(filepath.Join(sessionDir, "session.dpapi"))
	if string(gotApp) != "new" || string(gotSession) != "keep" {
		t.Fatalf("unexpected swap result: app=%q session=%q", gotApp, gotSession)
	}
}
