package unicorn

import (
	"bytes"
	"encoding/binary"
	"errors"
	"golang.org/x/sys/windows"
	"os"
	"path/filepath"
	"testing"
)

func peFixture() []byte {
	data := make([]byte, 4096)
	binary.LittleEndian.PutUint16(data, 0x5a4d)
	binary.LittleEndian.PutUint32(data[0x3c:], 0x80)
	binary.LittleEndian.PutUint32(data[0x80:], peSignature)
	binary.LittleEndian.PutUint16(data[0x80+20:], 240)
	optional := data[0x80+24:]
	binary.LittleEndian.PutUint16(optional, pe32PlusMagic)
	binary.LittleEndian.PutUint32(optional[56:], 4096)
	binary.LittleEndian.PutUint32(optional[108:], 16)
	binary.LittleEndian.PutUint32(optional[120:], 0x200)
	binary.LittleEndian.PutUint32(optional[124:], 40)
	return data
}
func parseFixture(data []byte) (uintptr, error) {
	return parsePEImports(uintptr(len(data)), func(offset, size uintptr) ([]byte, error) {
		if offset > uintptr(len(data)) || size > uintptr(len(data))-offset {
			return nil, errors.New("outside fixture")
		}
		return data[offset : offset+size], nil
	})
}
func TestPEHeadersRejectInvalidOffsetsAndSizes(t *testing.T) {
	if rva, err := parseFixture(peFixture()); err != nil || rva != 0x200 {
		t.Fatal("valid PE rejected", err)
	}
	for _, mutate := range []func([]byte){
		func(b []byte) { b[0] = 0 },
		func(b []byte) { binary.LittleEndian.PutUint32(b[0x3c:], ^uint32(0)) },
		func(b []byte) { binary.LittleEndian.PutUint16(b[0x80+20:], 127) },
		func(b []byte) { binary.LittleEndian.PutUint16(b[0x80+20:], 65535) },
		func(b []byte) { binary.LittleEndian.PutUint16(b[0x98:], 0x10b) },
		func(b []byte) { binary.LittleEndian.PutUint32(b[0x98+56:], 8192) },
		func(b []byte) { binary.LittleEndian.PutUint32(b[0x98+108:], 1) },
		func(b []byte) { binary.LittleEndian.PutUint32(b[0x98+120:], 4096) },
		func(b []byte) { binary.LittleEndian.PutUint32(b[0x98+124:], 4096) },
	} {
		data := peFixture()
		mutate(data)
		if _, err := parseFixture(data); err == nil {
			t.Fatal("malformed PE accepted")
		}
	}
	if _, err := parseFixture([]byte{1, 2}); err == nil {
		t.Fatal("short header accepted")
	}
}
func allocateTestMemory(t *testing.T, size uintptr) uintptr {
	t.Helper()
	address, err := windows.VirtualAlloc(0, size, memCommit|memReserve, pageReadWrite)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { windows.VirtualFree(address, 0, 0x8000) })
	return address
}
func TestNativeCopyRejectsBadAddressesAndUncommittedPages(t *testing.T) {
	for _, address := range []uintptr{0, 1, ^uintptr(0) - 4} {
		if _, err := readNativeMemory(address, 8); err == nil {
			t.Fatal("invalid read accepted")
		}
		if err := writeNativeMemory(address, []byte("fixture!")); err == nil {
			t.Fatal("invalid write accepted")
		}
	}
	address := allocateTestMemory(t, 4096)
	if err := writeNativeMemory(address, []byte("fixture")); err != nil {
		t.Fatal(err)
	}
	data, err := readNativeMemory(address, 7)
	if err != nil || !bytes.Equal(data, []byte("fixture")) {
		t.Fatal("copy failed", err)
	}
	var old uint32
	if err := windows.VirtualProtect(address, 4096, windows.PAGE_NOACCESS, &old); err != nil {
		t.Fatal(err)
	}
	if _, err := readNativeMemory(address, 7); err == nil {
		t.Fatal("inaccessible page read")
	}
	if err := writeNativeMemory(address, []byte("fixture")); err == nil {
		t.Fatal("inaccessible page write")
	}
	if err := requireImageRange(^uintptr(0)-8, 16, ^uintptr(0)-8, 8); err == nil {
		t.Fatal("overflow accepted")
	}
}
func TestImagePatternCrossesChunkBoundaryAndRejectsDuplicates(t *testing.T) {
	size := uintptr(2 * maxNativeRead)
	base := allocateTestMemory(t, size)
	pattern := []byte("unique-fixture-pattern")
	at := base + maxNativeRead - 5
	if err := writeNativeMemory(at, pattern); err != nil {
		t.Fatal(err)
	}
	found, err := findImagePattern(base, size, pattern)
	if err != nil || found != at {
		t.Fatal("boundary pattern missed", err)
	}
	if err := writeNativeMemory(base+8, pattern); err != nil {
		t.Fatal(err)
	}
	if _, err := findImagePattern(base, size, pattern); err == nil {
		t.Fatal("ambiguous pattern accepted")
	}
}
func TestImportReplacementRestoresProtection(t *testing.T) {
	base := allocateTestMemory(t, 4096)
	var old uint32
	if err := windows.VirtualProtect(base, 4096, windows.PAGE_READONLY, &old); err != nil {
		t.Fatal(err)
	}
	if err := replaceImport(base, 0x1234); err != nil {
		t.Fatal(err)
	}
	data, err := readNativeMemory(base, 8)
	if err != nil || binary.LittleEndian.Uint64(data) != 0x1234 {
		t.Fatal("replacement failed", err)
	}
	var info windows.MemoryBasicInformation
	if err := windows.VirtualQuery(base, &info, 48); err != nil || info.Protect != windows.PAGE_READONLY {
		t.Fatal("page protection not restored", err)
	}
}
func TestFileMatchesSHA256RejectsNonRegularTarget(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "libunicorn.dll")
	if err := os.Mkdir(dir, 0755); err != nil {
		t.Fatal(err)
	}
	if _, err := fileMatchesSHA256(dir, "00"); err == nil {
		t.Fatal("directory accepted as checksum target")
	}
}
