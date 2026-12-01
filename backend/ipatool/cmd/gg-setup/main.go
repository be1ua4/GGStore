//go:build windows

// GG IPA standalone self-extracting Windows installer.
// Verifies the appended ZIP payload by exact size, SHA-256 and BUILD-PROVENANCE.json
// before swapping into %LOCALAPPDATA%\GG IPA\App (no admin privileges required).
package main

import (
	"archive/zip"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"

	"golang.org/x/sys/windows/registry"
)

var (
	appVersion    = "0.16"
	payloadSize   = "0"
	payloadSHA256 = ""
)

const (
	maxZipEntries   = 20000
	maxFileBytes    = 256 << 20
	maxUnpackedSize = 1 << 30
)

var (
	user32      = syscall.NewLazyDLL("user32.dll")
	messageBoxW = user32.NewProc("MessageBoxW")
)

func showError(title, text string) {
	t, _ := syscall.UTF16PtrFromString(title)
	m, _ := syscall.UTF16PtrFromString(text)
	_, _, _ = messageBoxW.Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), 0x10)
}

func randomHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

type provenanceFile struct {
	Files map[string]string `json:"files"`
}

func fileSHA256(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func extractVerifiedPayload(exePath string, size int64, expectedSHA256, stagingDir string) error {
	if size <= 0 || len(expectedSHA256) != 64 {
		return errors.New("установщик не содержит встроенный пакет приложения")
	}
	f, err := os.Open(exePath)
	if err != nil {
		return err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return err
	}
	if info.Size() <= size {
		return errors.New("размер установщика повреждён")
	}
	offset := info.Size() - size
	section := io.NewSectionReader(f, offset, size)
	h := sha256.New()
	if _, err := io.Copy(h, section); err != nil {
		return err
	}
	if !strings.EqualFold(hex.EncodeToString(h.Sum(nil)), expectedSHA256) {
		return errors.New("контрольная сумма пакета установки не совпадает")
	}
	if _, err := section.Seek(0, io.SeekStart); err != nil {
		return err
	}
	reader, err := zip.NewReader(section, size)
	if err != nil {
		return fmt.Errorf("повреждённый архив установки: %w", err)
	}
	if len(reader.File) > maxZipEntries {
		return errors.New("слишком много файлов в архиве установки")
	}
	if err := os.MkdirAll(stagingDir, 0755); err != nil {
		return err
	}
	stageAbs, err := filepath.Abs(stagingDir)
	if err != nil {
		return err
	}
	var totalUnpacked int64
	for _, entry := range reader.File {
		name := entry.Name
		if strings.HasPrefix(name, "/") || strings.Contains(name, "\\") || strings.Contains(name, ":") || entry.Mode()&os.ModeSymlink != 0 {
			return errors.New("недопустимая запись в архиве установки")
		}
		parts := strings.Split(name, "/")
		if len(parts) == 0 || parts[0] != "GG-IPA" {
			return errors.New("неверная структура архива установки")
		}
		for _, part := range parts {
			if part == ".." {
				return errors.New("небезопасный путь в архиве установки")
			}
		}
		if entry.FileInfo().IsDir() || strings.HasSuffix(name, "/") {
			continue
		}
		relParts := parts[1:]
		if len(relParts) == 0 {
			continue
		}
		target := filepath.Join(append([]string{stageAbs}, relParts...)...)
		relCheck, err := filepath.Rel(stageAbs, target)
		if err != nil || relCheck == ".." || strings.HasPrefix(relCheck, ".."+string(filepath.Separator)) {
			return errors.New("путь файла выходит за пределы каталога установки")
		}
		if err := os.MkdirAll(filepath.Dir(target), 0755); err != nil {
			return err
		}
		rc, err := entry.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(target, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0644)
		if err != nil {
			rc.Close()
			return err
		}
		written, copyErr := io.Copy(out, io.LimitReader(rc, maxFileBytes+1))
		closeErr := out.Close()
		_ = rc.Close()
		if copyErr != nil {
			return copyErr
		}
		if closeErr != nil {
			return closeErr
		}
		if written > maxFileBytes {
			return errors.New("файл в пакете превышает допустимый размер")
		}
		totalUnpacked += written
		if totalUnpacked > maxUnpackedSize {
			return errors.New("общий размер распаковки превышает допустимый предел")
		}
	}
	exeTarget := filepath.Join(stageAbs, "GG-IPA.exe")
	if st, err := os.Stat(exeTarget); err != nil || st.IsDir() {
		return errors.New("в пакете отсутствует GG-IPA.exe")
	}
	provRaw, err := os.ReadFile(filepath.Join(stageAbs, "BUILD-PROVENANCE.json"))
	if err != nil {
		return errors.New("отсутствует BUILD-PROVENANCE.json")
	}
	var prov provenanceFile
	if err := json.Unmarshal(provRaw, &prov); err != nil || len(prov.Files) == 0 {
		return errors.New("некорректный BUILD-PROVENANCE.json")
	}
	actualFiles := map[string]string{}
	if err := filepath.WalkDir(stageAbs, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if d.IsDir() {
			return nil
		}
		rel, err := filepath.Rel(stageAbs, path)
		if err != nil {
			return err
		}
		actualFiles[filepath.ToSlash(rel)] = path
		return nil
	}); err != nil {
		return err
	}
	if len(actualFiles) != len(prov.Files)+1 {
		return errors.New("состав распакованных файлов не совпадает с BUILD-PROVENANCE.json")
	}
	for rel, expected := range prov.Files {
		path, ok := actualFiles[rel]
		if !ok {
			return errors.New("отсутствует обязательный файл: " + rel)
		}
		digest, err := fileSHA256(path)
		if err != nil || !strings.EqualFold(digest, expected) {
			return errors.New("контрольная сумма файла не совпадает: " + rel)
		}
	}
	return nil
}

func swapInstallDir(stagingDir, targetDir string) error {
	if err := os.MkdirAll(filepath.Dir(targetDir), 0755); err != nil {
		return err
	}
	backupDir := ""
	if _, err := os.Lstat(targetDir); err == nil {
		backupDir = targetDir + ".backup-" + randomHex(6)
		var renameErr error
		for i := 0; i < 8; i++ {
			renameErr = os.Rename(targetDir, backupDir)
			if renameErr == nil {
				break
			}
			time.Sleep(350 * time.Millisecond)
		}
		if renameErr != nil {
			return errors.New("не удалось обновить каталог установки — закройте GG IPA и повторите")
		}
	}
	if err := os.Rename(stagingDir, targetDir); err != nil {
		if backupDir != "" {
			_ = os.Rename(backupDir, targetDir)
		}
		return fmt.Errorf("не удалось разместить файлы приложения: %w", err)
	}
	if backupDir != "" {
		_ = os.RemoveAll(backupDir)
	}
	return nil
}

func createShortcut(lnkPath, exePath, description string) error {
	script := `$w = New-Object -ComObject WScript.Shell; ` +
		`$s = $w.CreateShortcut($env:GG_LNK); ` +
		`$s.TargetPath = $env:GG_EXE; ` +
		`$s.WorkingDirectory = $env:GG_DIR; ` +
		`$s.Description = $env:GG_DESC; ` +
		`$s.Save()`
	cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	cmd.Env = append(os.Environ(),
		"GG_LNK="+lnkPath,
		"GG_EXE="+exePath,
		"GG_DIR="+filepath.Dir(exePath),
		"GG_DESC="+description,
	)
	return cmd.Run()
}

func createShortcuts(exePath string) {
	if profile, err := os.UserHomeDir(); err == nil {
		desktop := filepath.Join(profile, "Desktop")
		if info, err := os.Stat(desktop); err == nil && info.IsDir() {
			_ = createShortcut(filepath.Join(desktop, "GG IPA.lnk"), exePath, "GG IPA")
		}
	}
	if appData := os.Getenv("APPDATA"); appData != "" {
		programs := filepath.Join(appData, "Microsoft", "Windows", "Start Menu", "Programs")
		if info, err := os.Stat(programs); err == nil && info.IsDir() {
			_ = createShortcut(filepath.Join(programs, "GG IPA.lnk"), exePath, "GG IPA")
		}
	}
}

func registerUninstall(exePath, version string) error {
	key, _, err := registry.CreateKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Uninstall\GG IPA`, registry.SET_VALUE)
	if err != nil {
		return err
	}
	defer key.Close()
	_ = key.SetStringValue("DisplayName", "GG IPA")
	_ = key.SetStringValue("DisplayVersion", version)
	_ = key.SetStringValue("Publisher", "GG IPA")
	_ = key.SetStringValue("InstallLocation", filepath.Dir(exePath))
	_ = key.SetStringValue("DisplayIcon", exePath)
	_ = key.SetStringValue("UninstallString", fmt.Sprintf(`"%s" --uninstall`, exePath))
	_ = key.SetDWordValue("NoModify", 1)
	_ = key.SetDWordValue("NoRepair", 1)
	return nil
}

func run() error {
	silent := flag.Bool("silent", false, "")
	noLaunch := flag.Bool("no-launch", false, "")
	skipSystem := flag.Bool("skip-system-integration", false, "")
	targetFlag := flag.String("target", "", "")
	flag.Parse()
	_ = silent

	size, err := strconv.ParseInt(payloadSize, 10, 64)
	if err != nil {
		return errors.New("некорректный размер встроенного пакета")
	}
	localAppData := os.Getenv("LOCALAPPDATA")
	if localAppData == "" {
		home, err := os.UserHomeDir()
		if err != nil {
			return err
		}
		localAppData = filepath.Join(home, "AppData", "Local")
	}
	targetDir := *targetFlag
	if targetDir == "" {
		targetDir = filepath.Join(localAppData, "GG IPA", "App")
	}
	targetDir, err = filepath.Abs(targetDir)
	if err != nil {
		return err
	}
	exePath, err := os.Executable()
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(targetDir), 0755); err != nil {
		return err
	}
	stagingDir := filepath.Join(filepath.Dir(targetDir), ".install-staging-"+randomHex(6))
	defer os.RemoveAll(stagingDir)

	if err := extractVerifiedPayload(exePath, size, payloadSHA256, stagingDir); err != nil {
		return err
	}
	if err := swapInstallDir(stagingDir, targetDir); err != nil {
		return err
	}
	installedExe := filepath.Join(targetDir, "GG-IPA.exe")
	if !*skipSystem {
		createShortcuts(installedExe)
		_ = registerUninstall(installedExe, appVersion)
	}
	if !*noLaunch {
		cmd := exec.Command(installedExe)
		cmd.Dir = targetDir
		cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x00000008 | 0x00000200}
		if err := cmd.Start(); err != nil {
			return fmt.Errorf("приложение установлено, но не удалось запустить GG-IPA.exe: %w", err)
		}
	}
	return nil
}

func main() {
	isSilent := false
	for _, arg := range os.Args[1:] {
		if arg == "--silent" {
			isSilent = true
		}
	}
	if err := run(); err != nil {
		if !isSilent {
			showError("Установка GG IPA", "Не удалось установить GG IPA:\n\n"+err.Error())
		}
		os.Exit(1)
	}
}
