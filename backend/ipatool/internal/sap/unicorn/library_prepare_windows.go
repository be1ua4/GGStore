package unicorn

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"golang.org/x/sys/windows"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"unsafe"
)

const (
	peSignature            = 0x00004550
	pe32PlusMagic          = 0x020b
	peImportDescriptorSize = 20
	peOrdinalFlag64        = uint64(1 << 63)
	memCommit              = 0x1000
	memReserve             = 0x2000
	pageReadWrite          = 0x04
	pageExecuteReadWrite   = 0x40
	maxMappedImage         = 512 << 20
	maxNativeRead          = 64 << 10
)

var (
	prepareLibraryMu     sync.Mutex
	originalVirtualAlloc atomic.Uintptr
	virtualAllocHook     = syscall.NewCallback(commitVirtualAlloc)
)

// Native addresses remain opaque integers. Windows copies readable ranges into
// Go-owned buffers; no uintptr is reinterpreted as a Go pointer or slice.
func readNativeMemory(address, size uintptr) ([]byte, error) {
	if address == 0 || size == 0 || size > maxNativeRead || address > ^uintptr(0)-size {
		return nil, errors.New("invalid native memory range")
	}
	data := make([]byte, int(size))
	var count uintptr
	if err := windows.ReadProcessMemory(windows.CurrentProcess(), address, &data[0], size, &count); err != nil || count != size {
		return nil, errors.New("native memory range is not fully readable")
	}
	return data, nil
}
func writeNativeMemory(address uintptr, data []byte) error {
	if address == 0 || len(data) == 0 || len(data) > maxNativeRead || address > ^uintptr(0)-uintptr(len(data)) {
		return errors.New("invalid native write range")
	}
	var count uintptr
	if err := windows.WriteProcessMemory(windows.CurrentProcess(), address, &data[0], uintptr(len(data)), &count); err != nil || count != uintptr(len(data)) {
		return errors.New("native memory range is not fully writable")
	}
	return nil
}
func readImageBytes(base, size, address, length uintptr) ([]byte, error) {
	if err := requireImageRange(base, size, address, length); err != nil {
		return nil, err
	}
	return readNativeMemory(address, length)
}

func prepareLibrary(handle syscall.Handle) error {
	prepareLibraryMu.Lock()
	defer prepareLibraryMu.Unlock()
	base := uintptr(handle)
	imageSize, imports, err := peImports(base)
	if err != nil {
		return err
	}
	address, err := findImport(base, imageSize, imports, "kernel32.dll", "VirtualAlloc")
	if err != nil {
		return err
	}
	raw, err := readImageBytes(base, imageSize, address, 8)
	if err != nil {
		return err
	}
	current := uintptr(binary.LittleEndian.Uint64(raw))
	if current == 0 {
		return errors.New("VirtualAlloc import is empty")
	}
	if current != virtualAllocHook {
		known := originalVirtualAlloc.Load()
		if known != 0 && known != current {
			return errors.New("VirtualAlloc import changed unexpectedly")
		}
		originalVirtualAlloc.Store(current)
		if err := replaceImport(address, virtualAllocHook); err != nil {
			return fmt.Errorf("replace VirtualAlloc import: %w", err)
		}
	} else if originalVirtualAlloc.Load() == 0 {
		return errors.New("VirtualAlloc hook has no original function")
	}
	return prepareArchitectureLibrary(base, imageSize, imports)
}

// The loader's module bounds are authoritative, rather than sizes supplied by
// an unchecked PE header. Header parsing is independently testable on byte data.
func peImports(base uintptr) (uintptr, uintptr, error) {
	var info windows.ModuleInfo
	if err := windows.GetModuleInformation(windows.CurrentProcess(), windows.Handle(base), &info, uint32(unsafe.Sizeof(info))); err != nil {
		return 0, 0, errors.New("cannot query loaded module bounds")
	}
	size := uintptr(info.SizeOfImage)
	if info.BaseOfDll != base {
		return 0, 0, errors.New("module base mismatch")
	}
	if err := requireImageRange(base, size, base, 64); err != nil {
		return 0, 0, err
	}
	read := func(offset, length uintptr) ([]byte, error) { return readImageBytes(base, size, base+offset, length) }
	rva, err := parsePEImports(size, read)
	if err != nil {
		return 0, 0, err
	}
	return size, base + rva, nil
}
func parsePEImports(size uintptr, read func(uintptr, uintptr) ([]byte, error)) (uintptr, error) {
	if size < 64 || size > maxMappedImage {
		return 0, errors.New("invalid module size")
	}
	dos, err := read(0, 64)
	if err != nil || len(dos) != 64 {
		return 0, errors.New("unreadable DOS header")
	}
	if binary.LittleEndian.Uint16(dos) != 0x5a4d {
		return 0, errors.New("invalid DOS header")
	}
	ntOffset := uintptr(binary.LittleEndian.Uint32(dos[0x3c:]))
	if ntOffset < 64 || ntOffset > size-24 {
		return 0, errors.New("PE header outside module")
	}
	nt, err := read(ntOffset, 24)
	if err != nil || len(nt) != 24 || binary.LittleEndian.Uint32(nt) != peSignature {
		return 0, errors.New("invalid PE header")
	}
	optionalSize := uintptr(binary.LittleEndian.Uint16(nt[20:]))
	optionalOffset := ntOffset + 24
	if optionalSize < 128 || optionalSize > 4096 || optionalSize > size-optionalOffset {
		return 0, errors.New("invalid optional header size")
	}
	optional, err := read(optionalOffset, optionalSize)
	if err != nil || uintptr(len(optional)) != optionalSize {
		return 0, errors.New("unreadable optional header")
	}
	if binary.LittleEndian.Uint16(optional) != pe32PlusMagic {
		return 0, errors.New("module is not PE32+")
	}
	if uintptr(binary.LittleEndian.Uint32(optional[56:])) != size || binary.LittleEndian.Uint32(optional[108:]) < 2 {
		return 0, errors.New("PE image size or directory count mismatch")
	}
	rva := uintptr(binary.LittleEndian.Uint32(optional[120:]))
	directorySize := uintptr(binary.LittleEndian.Uint32(optional[124:]))
	if rva == 0 || rva >= size || directorySize < peImportDescriptorSize || directorySize > size-rva {
		return 0, errors.New("invalid PE import directory range")
	}
	return rva, nil
}

func findImport(base, imageSize, imports uintptr, dll, function string) (uintptr, error) {
	if err := requireImageRange(base, imageSize, imports, peImportDescriptorSize); err != nil {
		return 0, err
	}
	offset := imports - base
	for descriptorCount := 0; descriptorCount < 4096; descriptorCount++ {
		raw, err := readImageBytes(base, imageSize, base+offset, peImportDescriptorSize)
		if err != nil {
			return 0, err
		}
		nameRVA := uintptr(binary.LittleEndian.Uint32(raw[12:]))
		if nameRVA == 0 {
			break
		}
		name, err := readImageString(base, imageSize, nameRVA)
		if err != nil {
			return 0, err
		}
		if strings.EqualFold(name, dll) {
			names := uintptr(binary.LittleEndian.Uint32(raw))
			addresses := uintptr(binary.LittleEndian.Uint32(raw[16:]))
			if names == 0 || addresses == 0 || names >= imageSize || addresses >= imageSize {
				return 0, errors.New("invalid import thunk range")
			}
			count := min((imageSize-names)/8, (imageSize-addresses)/8, uintptr(65536))
			for index := uintptr(0); index < count; index++ {
				entry, err := readImageBytes(base, imageSize, base+names+index*8, 8)
				if err != nil {
					return 0, err
				}
				nameEntry := binary.LittleEndian.Uint64(entry)
				if nameEntry == 0 {
					break
				}
				if nameEntry&peOrdinalFlag64 != 0 {
					continue
				}
				if nameEntry >= uint64(imageSize) || imageSize-uintptr(nameEntry) < 3 {
					return 0, errors.New("import name outside module")
				}
				name, err := readImageString(base, imageSize, uintptr(nameEntry)+2)
				if err != nil {
					return 0, err
				}
				if name == function {
					return base + addresses + index*8, nil
				}
			}
			break
		}
		if imageSize-offset < 2*peImportDescriptorSize {
			break
		}
		offset += peImportDescriptorSize
	}
	return 0, fmt.Errorf("%s!%s import was not found", dll, function)
}

func findImagePattern(base, imageSize uintptr, pattern []byte) (uintptr, error) {
	if len(pattern) == 0 || len(pattern) > 4096 {
		return 0, errors.New("invalid instruction pattern")
	}
	if err := requireImageRange(base, imageSize, base, 1); err != nil {
		return 0, err
	}
	var tail []byte
	var found uintptr
	for offset := uintptr(0); offset < imageSize; {
		amount := min(uintptr(maxNativeRead), imageSize-offset)
		block, err := readImageBytes(base, imageSize, base+offset, amount)
		if err != nil {
			return 0, err
		}
		combined := append(tail, block...)
		for start := 0; start <= len(combined)-len(pattern); {
			index := bytes.Index(combined[start:], pattern)
			if index < 0 {
				break
			}
			index += start
			if found != 0 {
				return 0, errors.New("instruction pattern is not unique")
			}
			found = base + offset - uintptr(len(tail)) + uintptr(index)
			start = index + 1
		}
		keep := min(len(pattern)-1, len(combined))
		tail = append([]byte(nil), combined[len(combined)-keep:]...)
		offset += amount
	}
	if found == 0 {
		return 0, errors.New("instruction pattern was not found")
	}
	return found, nil
}

func replaceImport(address, replacement uintptr) error {
	raw, err := readNativeMemory(address, 8)
	if err != nil {
		return err
	}
	if binary.LittleEndian.Uint64(raw) == uint64(replacement) {
		return nil
	}
	var oldProtection uint32
	if err := windows.VirtualProtect(address, 8, pageReadWrite, &oldProtection); err != nil {
		return fmt.Errorf("make import table writable: %w", err)
	}
	binary.LittleEndian.PutUint64(raw, uint64(replacement))
	writeErr := writeNativeMemory(address, raw)
	var ignored uint32
	restoreErr := windows.VirtualProtect(address, 8, oldProtection, &ignored)
	return errors.Join(writeErr, restoreErr)
}
func commitVirtualAlloc(address, size, allocationType, protection uintptr) uintptr {
	if allocationType == memReserve && protection == pageExecuteReadWrite {
		allocationType |= memCommit
	}
	target := originalVirtualAlloc.Load()
	if target == 0 {
		return 0
	}
	result, _, _ := syscall.SyscallN(target, address, size, allocationType, protection)
	return result
}
func requireImageRange(base, imageSize, address, size uintptr) error {
	if base == 0 || imageSize == 0 || imageSize > maxMappedImage || base > ^uintptr(0)-imageSize || address < base || address-base > imageSize || size > imageSize-(address-base) {
		return errors.New("native image range is outside module bounds")
	}
	return nil
}
func readImageString(base, imageSize, rva uintptr) (string, error) {
	if rva >= imageSize {
		return "", errors.New("PE string outside module")
	}
	// Do not cross a page boundary before finding the terminator: an adjacent
	// page can be inaccessible even when the import name itself is readable.
	var data []byte
	for offset, limit := uintptr(0), min(uintptr(4096), imageSize-rva); offset < limit; {
		address := base + rva + offset
		amount := min(uintptr(64), limit-offset, uintptr(4096)-(address%4096))
		block, err := readImageBytes(base, imageSize, address, amount)
		if err != nil {
			return "", err
		}
		if end := bytes.IndexByte(block, 0); end >= 0 {
			return string(append(data, block[:end]...)), nil
		}
		data = append(data, block...)
		offset += amount
	}
	return "", errors.New("PE string not terminated within limit")
}
