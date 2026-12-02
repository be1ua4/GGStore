//go:build windows

// Package ggsecurity stores session material using current-user Windows DPAPI.
// It does not import sessions from other software or persist Apple passwords.
package ggsecurity

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/cookiejar"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
	"unsafe"

	"golang.org/x/net/publicsuffix"
	"golang.org/x/sys/windows"
)

const maxSessionSize = 8 << 20

var ErrMissing = errors.New("session missing; sign in again")

type Store struct {
	mu     sync.Mutex
	path   string
	values map[string][]byte
}

func Open(directory string) (*Store, error) {
	if !filepath.IsAbs(directory) {
		return nil, errors.New("session directory must be absolute")
	}
	if err := os.MkdirAll(directory, 0700); err != nil {
		return nil, err
	}
	s := &Store{path: filepath.Join(directory, "session.dpapi"), values: map[string][]byte{}}
	info, err := os.Lstat(s.path)
	if os.IsNotExist(err) {
		return s, nil
	}
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errors.New("invalid session file type")
	}
	if info.Size() > maxSessionSize {
		return nil, errors.New("invalid session size")
	}
	ciphertext, err := os.ReadFile(s.path)
	if err != nil {
		return nil, err
	}
	plain, err := unprotect(ciphertext)
	if err != nil {
		return nil, errors.New("cannot unlock Windows session")
	}
	defer clear(plain)
	if err = json.Unmarshal(plain, &s.values); err != nil || len(s.values) > 128 {
		return nil, errors.New("invalid session structure")
	}
	if s.values == nil {
		return nil, errors.New("invalid empty session structure")
	}
	return s, nil
}

func (s *Store) Get(key string) ([]byte, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	value, ok := s.values[key]
	if !ok {
		return nil, ErrMissing
	}
	return append([]byte(nil), value...), nil
}

func (s *Store) Set(key string, value []byte) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if len(key) > 128 || len(value) > maxSessionSize/2 {
		return errors.New("session item too large")
	}
	if key == "account" {
		// Defense in depth: reject accidental password persistence even if the
		// upstream Account struct is changed in a later merge.
		var account map[string]json.RawMessage
		if err := json.Unmarshal(value, &account); err != nil {
			return err
		}
		for name := range account {
			if strings.EqualFold(name, "password") || strings.EqualFold(name, "authCode") {
				delete(account, name)
			}
		}
		var err error
		value, err = json.Marshal(account)
		if err != nil {
			return err
		}
	}
	s.values[key] = append([]byte(nil), value...)
	if len(s.values) > 128 {
		return errors.New("too many session items")
	}
	return s.save()
}

func (s *Store) Remove(key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.values, key)
	return s.save()
}

func (s *Store) Clear() error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for key, value := range s.values {
		clear(value)
		delete(s.values, key)
	}
	return ClearSession(filepath.Dir(s.path))
}

// ClearAuthSession removes account tokens, cookies, and per-account recovery caches
// while preserving local machine provisioning state (anisette-v4 / gsa-anisette-v1)
// so re-signing in on the same PC does not look like a brand-new virtual machine.
func ClearAuthSession(directory string) error {
	if !filepath.IsAbs(directory) {
		return errors.New("session directory must be absolute")
	}
	s, err := Open(directory)
	if err != nil {
		return ClearSession(directory)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	for key, value := range s.values {
		if key == "anisette-v4" || key == "gsa-anisette-v1" {
			continue
		}
		clear(value)
		delete(s.values, key)
	}
	if len(s.values) == 0 {
		return ClearSession(directory)
	}
	return s.save()
}

// ClearSession also permits logout when a damaged DPAPI file cannot be opened.
// Only this app's exact session filename is removed; no recursive operation.
func ClearSession(directory string) error {
	if !filepath.IsAbs(directory) {
		return errors.New("session directory must be absolute")
	}
	err := os.Remove(filepath.Join(directory, "session.dpapi"))
	if os.IsNotExist(err) {
		return nil
	}
	return err
}

func (s *Store) save() error {
	plain, err := json.Marshal(s.values)
	if err != nil {
		return err
	}
	defer clear(plain)
	if len(plain) > maxSessionSize/2 {
		return errors.New("session too large")
	}
	ciphertext, err := protect(plain)
	if err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(s.path), ".session-*.dpapi")
	if err != nil {
		return err
	}
	name := f.Name()
	defer os.Remove(name)
	if _, err = f.Write(ciphertext); err != nil {
		f.Close()
		return err
	}
	if err = f.Sync(); err != nil {
		f.Close()
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	if info, err := os.Lstat(s.path); err == nil && !info.Mode().IsRegular() {
		return errors.New("invalid session file type")
	}
	return os.Rename(name, s.path)
}

func cryptBlob(input []byte, decrypt bool) ([]byte, error) {
	if len(input) == 0 || len(input) > maxSessionSize {
		return nil, errors.New("invalid DPAPI input")
	}
	in := windows.DataBlob{Size: uint32(len(input)), Data: &input[0]}
	var out windows.DataBlob
	var err error
	if decrypt {
		err = windows.CryptUnprotectData(&in, nil, nil, 0, nil, windows.CRYPTPROTECT_UI_FORBIDDEN, &out)
	} else {
		err = windows.CryptProtectData(&in, nil, nil, 0, nil, windows.CRYPTPROTECT_UI_FORBIDDEN, &out)
	}
	runtime.KeepAlive(input)
	if err != nil {
		return nil, err
	}
	defer windows.LocalFree(windows.Handle(uintptr(unsafe.Pointer(out.Data))))
	if out.Data == nil || out.Size > maxSessionSize {
		return nil, errors.New("invalid DPAPI result")
	}
	result := append([]byte(nil), unsafe.Slice(out.Data, int(out.Size))...)
	clear(unsafe.Slice(out.Data, int(out.Size)))
	return result, nil
}
func protect(b []byte) ([]byte, error)   { return cryptBlob(b, false) }
func unprotect(b []byte) ([]byte, error) { return cryptBlob(b, true) }

type cookieRecord struct {
	Origin string
	Cookie http.Cookie
}
type Cookies struct {
	mu      sync.Mutex
	jar     *cookiejar.Jar
	store   *Store
	records map[string]cookieRecord
}

func NewCookies(s *Store) (*Cookies, error) {
	jar, err := cookiejar.New(&cookiejar.Options{PublicSuffixList: publicsuffix.List})
	if err != nil {
		return nil, err
	}
	c := &Cookies{jar: jar, store: s, records: map[string]cookieRecord{}}
	data, err := s.Get("cookies")
	if errors.Is(err, ErrMissing) {
		return c, nil
	}
	if err != nil {
		return nil, err
	}
	defer clear(data)
	if err = json.Unmarshal(data, &c.records); err != nil || c.records == nil || len(c.records) > 1024 {
		return nil, errors.New("invalid cookie state")
	}
	for key, record := range c.records {
		u, err := url.Parse(record.Origin)
		if err != nil || !trusted(u) || (!record.Cookie.Expires.IsZero() && time.Now().After(record.Cookie.Expires)) {
			delete(c.records, key)
			continue
		}
		c.jar.SetCookies(u, []*http.Cookie{&record.Cookie})
	}
	return c, nil
}

func trusted(u *url.URL) bool {
	if u == nil || u.Scheme != "https" || u.User != nil {
		return false
	}
	h := strings.ToLower(u.Hostname())
	for _, base := range []string{"apple.com", "mzstatic.com", "cdn-apple.com", "aaplimg.com"} {
		if h == base || strings.HasSuffix(h, "."+base) {
			return u.Port() == "" || u.Port() == "443"
		}
	}
	return false
}

func (c *Cookies) Cookies(u *url.URL) []*http.Cookie {
	if !trusted(u) {
		return nil
	}
	return c.jar.Cookies(u)
}
func (c *Cookies) SetCookies(u *url.URL, values []*http.Cookie) {
	if !trusted(u) {
		return
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	c.jar.SetCookies(u, values)
	for _, cookie := range values {
		copy := *cookie
		domain := strings.ToLower(strings.TrimPrefix(copy.Domain, "."))
		if domain == "" {
			domain = u.Hostname()
		}
		if copy.Path == "" || !strings.HasPrefix(copy.Path, "/") {
			copy.Path = "/"
			if i := strings.LastIndex(u.Path, "/"); i > 0 {
				copy.Path = u.Path[:i]
			}
		}
		key := domain + "\n" + copy.Path + "\n" + copy.Name
		if copy.MaxAge < 0 || (copy.MaxAge == 0 && !copy.Expires.IsZero() && time.Now().After(copy.Expires)) {
			delete(c.records, key)
			continue
		}
		if copy.MaxAge > 0 {
			copy.Expires = time.Now().Add(time.Duration(min(copy.MaxAge, 12*3600)) * time.Second)
			copy.MaxAge = 0
		}
		// Session cookies survive CLI invocations within a bounded desktop session.
		if copy.Expires.IsZero() || copy.Expires.After(time.Now().Add(12*time.Hour)) {
			copy.Expires = time.Now().Add(12 * time.Hour)
		}
		origin := (&url.URL{Scheme: u.Scheme, Host: u.Host, Path: copy.Path}).String()
		if len(c.records) < 1024 || c.records[key].Origin != "" {
			c.records[key] = cookieRecord{Origin: origin, Cookie: copy}
		}
	}
}
func (c *Cookies) Save() error {
	c.mu.Lock()
	defer c.mu.Unlock()
	for key, r := range c.records {
		if !r.Cookie.Expires.IsZero() && time.Now().After(r.Cookie.Expires) {
			delete(c.records, key)
		}
	}
	data, err := json.Marshal(c.records)
	if err != nil {
		return fmt.Errorf("encode cookies: %w", err)
	}
	defer clear(data)
	return c.store.Set("cookies", data)
}
