//go:build windows

package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"golang.org/x/sys/windows"
	"os"
	"path/filepath"
	"runtime"
	"strings"
)

var errEngineBusy = errors.New("another engine operation is active")
var errAccountChanged = errors.New("account scope changed")

func validateAccountScope(scope string) error {
	if len(scope) != 64 {
		return errArguments
	}
	if _, err := hex.DecodeString(scope); err != nil {
		return errArguments
	}
	return nil
}
func matchesAccountScope(scope, email string) bool {
	digest := sha256.Sum256([]byte(strings.ToLower(strings.TrimSpace(email))))
	return strings.EqualFold(scope, hex.EncodeToString(digest[:]))
}

// A mutex is owned by an OS thread. Pin that thread until releasing it.
// The per-Windows-user Local\ name scopes the lock to the user's session; no account/token is stored.
func acquireEngineLock() (func(), error) {
	user, err := windows.GetCurrentProcessToken().GetTokenUser()
	if err != nil {
		return nil, err
	}
	profileScope := strings.ToLower(filepath.Clean(strings.TrimSpace(os.Getenv("LOCALAPPDATA"))))
	digest := sha256.Sum256([]byte(user.User.Sid.String() + "|" + profileScope))
	name, err := windows.UTF16PtrFromString("Local\\GGIPA.Engine." + hex.EncodeToString(digest[:]))
	if err != nil {
		return nil, err
	}
	runtime.LockOSThread()
	handle, err := windows.CreateMutex(nil, true, name)
	if err != nil {
		if handle != 0 {
			windows.CloseHandle(handle)
		}
		runtime.UnlockOSThread()
		if errors.Is(err, windows.ERROR_ALREADY_EXISTS) {
			return nil, errEngineBusy
		}
		return nil, err
	}
	return func() { windows.ReleaseMutex(handle); windows.CloseHandle(handle); runtime.UnlockOSThread() }, nil
}
