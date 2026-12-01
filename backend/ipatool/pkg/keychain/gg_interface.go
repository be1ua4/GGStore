//go:build ggengine

package keychain

import "io/fs"

var ErrKeyNotFound = fs.ErrNotExist

// Only the interface is linked into GG IPA. Legacy OS keyring providers,
// their third-party clients and the upstream CLI are excluded from this build.
type Keychain interface {
	Get(key string) ([]byte, error)
	Set(key string, data []byte) error
	Remove(key string) error
}
