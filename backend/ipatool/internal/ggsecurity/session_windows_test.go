//go:build windows

package ggsecurity

import (
	"bytes"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"testing"

	"github.com/majd/ipatool/v2/pkg/appstore"
)

func TestDPAPIAndPasswordSuppression(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	account := appstore.Account{Email: "fixture@example.com", Password: "never-persist-fixture-password", PasswordToken: "fixture-sensitive-token"}
	data, err := json.Marshal(account)
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Contains(data, []byte(account.Password)) {
		t.Fatal("Account serialization retained password")
	}
	// Bypass Account serialization to exercise independent storage filtering.
	if err = s.Set("account", []byte(`{"password":"never-persist-fixture-password","passwordToken":"fixture-sensitive-token"}`)); err != nil {
		t.Fatal(err)
	}
	disk, err := os.ReadFile(filepath.Join(dir, "session.dpapi"))
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Contains(disk, []byte("fixture-sensitive-token")) || bytes.Contains(disk, []byte("never-persist")) {
		t.Fatal("plaintext credential on disk")
	}
	reopened, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	restored, err := reopened.Get("account")
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Contains(restored, []byte("never-persist")) || bytes.Contains(restored, []byte(`"password"`)) {
		t.Fatal("saved password not removed")
	}
	if !bytes.Contains(restored, []byte("fixture-sensitive-token")) {
		t.Fatal("session token not restored")
	}
	var legacy appstore.Account
	if err := json.Unmarshal([]byte(`{"password":"legacy-password"}`), &legacy); err != nil {
		t.Fatal(err)
	}
	if legacy.Password != "" {
		t.Fatal("legacy password was deserialized")
	}
	if err = reopened.Clear(); err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(filepath.Join(dir, "session.dpapi")); !os.IsNotExist(err) {
		t.Fatal("logout retained session file")
	}
}

func TestTamperedDPAPIIsRejected(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	if err = s.Set("account", []byte(`{"passwordToken":"test-token"}`)); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "session.dpapi")
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	data[len(data)-1] ^= 0x40
	if err = os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = Open(dir); err == nil {
		t.Fatal("tampered session accepted")
	}
	if err = ClearSession(dir); err != nil {
		t.Fatal("cannot clear damaged session", err)
	}
	if _, err = os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("damaged session retained")
	}
}

func TestNullCookieStateIsRejected(t *testing.T) {
	s, err := Open(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	if err = s.Set("cookies", []byte("null")); err != nil {
		t.Fatal(err)
	}
	if _, err = NewCookies(s); err == nil {
		t.Fatal("null cookies accepted")
	}
}

func TestCookiesRespectScopeAndDeletionAcrossProcesses(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	c, err := NewCookies(s)
	if err != nil {
		t.Fatal(err)
	}
	origin, _ := url.Parse("https://auth.itunes.apple.com/auth/login?never-save-this-query=fixture")
	c.SetCookies(origin, []*http.Cookie{{Name: "fixture-session", Value: "fixture-secret", Path: "/auth", Secure: true, HttpOnly: true}})
	if err = c.Save(); err != nil {
		t.Fatal(err)
	}
	saved, _ := s.Get("cookies")
	if bytes.Contains(saved, []byte("never-save-this-query")) {
		t.Fatal("URL query persisted")
	}
	if _, err = os.Stat(filepath.Join(dir, "cookies.json")); !os.IsNotExist(err) {
		t.Fatal("plaintext cookie file created")
	}
	s, err = Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	c, err = NewCookies(s)
	if err != nil {
		t.Fatal(err)
	}
	if len(c.Cookies(origin)) != 1 {
		t.Fatal("cookie not restored")
	}
	for _, raw := range []string{"https://evil.example/auth", "http://auth.itunes.apple.com/auth", "https://auth.itunes.apple.com/other", "https://auth.itunes.apple.com.evil.example/auth"} {
		u, _ := url.Parse(raw)
		if len(c.Cookies(u)) != 0 {
			t.Fatal("cookie leaked to", raw)
		}
	}
	c.SetCookies(origin, []*http.Cookie{{Name: "fixture-session", Path: "/auth", MaxAge: -1}})
	if err = c.Save(); err != nil {
		t.Fatal(err)
	}
	s, err = Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	c, err = NewCookies(s)
	if err != nil {
		t.Fatal(err)
	}
	if len(c.Cookies(origin)) != 0 {
		t.Fatal("deleted cookie resurrected")
	}
}

func TestMissingSessionIsExplicit(t *testing.T) {
	s, err := Open(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	_, err = s.Get("account")
	if !errors.Is(err, ErrMissing) {
		t.Fatal(err)
	}
}

func TestOpenRejectsNonRegularSessionPath(t *testing.T) {
	dir := t.TempDir()
	if err := os.Mkdir(filepath.Join(dir, "session.dpapi"), 0700); err != nil {
		t.Fatal(err)
	}
	if _, err := Open(dir); err == nil {
		t.Fatal("directory at session.dpapi accepted")
	}
}

func TestClearAuthSessionPreservesMachineIdentity(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	for k, v := range map[string]string{
		"account":              `{"email":"user@example.com","passwordToken":"secret-token"}`,
		"cookies":              `{"cookie":{}}`,
		"recovered-apps-v1:42": `[{"id":1}]`,
		"anisette-v4":          `{"identifier":"keep-store"}`,
		"gsa-anisette-v1":      `{"identifier":"keep-gsa"}`,
	} {
		if err := s.Set(k, []byte(v)); err != nil {
			t.Fatal(err)
		}
	}
	if err := ClearAuthSession(dir); err != nil {
		t.Fatal(err)
	}
	reopened, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	for _, removed := range []string{"account", "cookies", "recovered-apps-v1:42"} {
		if _, err := reopened.Get(removed); !errors.Is(err, ErrMissing) {
			t.Fatalf("expected %s to be removed, got err=%v", removed, err)
		}
	}
	for _, kept := range []string{"anisette-v4", "gsa-anisette-v1"} {
		if v, err := reopened.Get(kept); err != nil || len(v) == 0 {
			t.Fatalf("expected %s to be preserved, got len=%d err=%v", kept, len(v), err)
		}
	}

	// Damaged DPAPI files still get removed cleanly.
	if err := os.WriteFile(filepath.Join(dir, "session.dpapi"), []byte("corrupt-dpapi"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := ClearAuthSession(dir); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(dir, "session.dpapi")); !os.IsNotExist(err) {
		t.Fatal("expected damaged session file to be removed")
	}
}
