//go:build windows

// GGStore standalone Windows installer (GUI wizard + silent/CI mode).
// Verifies the appended ZIP payload by exact size, SHA-256 and BUILD-PROVENANCE.json
// before atomically swapping into the target folder (default %LOCALAPPDATA%\GGStore\App).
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

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

var (
	appVersion    = "1.0.0"
	payloadSize   = "0"
	payloadSHA256 = ""
)

const (
	maxZipEntries   = 20000
	maxFileBytes    = 256 << 20
	maxUnpackedSize = 1 << 30
)

type existingInstall struct {
	Found            bool
	IsLegacy         bool
	InstallDir       string
	LegacyInstallDir string
	InstalledVersion string
}

type installOptions struct {
	TargetDir        string
	LegacyDir        string
	CreateDesktop    bool
	LaunchAfter      bool
	SkipSystem       bool
	ProgressCallback func(percent int, status string)
}

type provenanceFile struct {
	Files map[string]string `json:"files"`
}

func randomHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func defaultInstallDir() string {
	localAppData := os.Getenv("LOCALAPPDATA")
	if localAppData == "" {
		if home, err := os.UserHomeDir(); err == nil {
			localAppData = filepath.Join(home, "AppData", "Local")
		}
	}
	return filepath.Join(localAppData, "GGStore", "App")
}

func detectExistingInstall() existingInstall {
	for _, entry := range []struct {
		keyName string
		exeName string
		legacy  bool
	}{
		{`Software\Microsoft\Windows\CurrentVersion\Uninstall\GGStore`, "GGStore.exe", false},
		{`Software\Microsoft\Windows\CurrentVersion\Uninstall\GG IPA`, "GG-IPA.exe", true},
	} {
		k, err := registry.OpenKey(registry.CURRENT_USER, entry.keyName, registry.QUERY_VALUE)
		if err == nil {
			loc, _, errLoc := k.GetStringValue("InstallLocation")
			ver, _, _ := k.GetStringValue("DisplayVersion")
			k.Close()
			if errLoc == nil && loc != "" {
				if st, err := os.Stat(filepath.Join(loc, entry.exeName)); err == nil && !st.IsDir() {
					if entry.legacy {
						return existingInstall{
							Found:            true,
							IsLegacy:         true,
							InstallDir:       defaultInstallDir(),
							LegacyInstallDir: loc,
							InstalledVersion: ver,
						}
					}
					return existingInstall{Found: true, InstallDir: loc, InstalledVersion: ver}
				}
			}
		}
	}
	defDir := defaultInstallDir()
	if st, err := os.Stat(filepath.Join(defDir, "GGStore.exe")); err == nil && !st.IsDir() {
		return existingInstall{Found: true, InstallDir: defDir}
	}
	return existingInstall{InstallDir: defDir}
}

func stopRunningApp() {
	snap, err := windows.CreateToolhelp32Snapshot(windows.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return
	}
	defer windows.CloseHandle(snap)

	var pe windows.ProcessEntry32
	pe.Size = uint32(unsafe.Sizeof(pe))
	pids := map[uint32]bool{}
	if err := windows.Process32First(snap, &pe); err == nil {
		for {
			name := strings.ToLower(windows.UTF16ToString(pe.ExeFile[:]))
			if name == "ggstore.exe" || name == "gg-ipa.exe" {
				pids[pe.ProcessID] = true
			}
			if err := windows.Process32Next(snap, &pe); err != nil {
				break
			}
		}
	}
	if len(pids) == 0 {
		return
	}
	// Request graceful WM_CLOSE first.
	cb := syscall.NewCallback(func(hwnd uintptr, lparam uintptr) uintptr {
		var pid uint32
		_, _, _ = getWindowThreadProcessId.Call(hwnd, uintptr(unsafe.Pointer(&pid)))
		if pids[pid] {
			_, _, _ = postMessageW.Call(hwnd, 0x0010 /* WM_CLOSE */, 0, 0)
		}
		return 1
	})
	_, _, _ = enumWindows.Call(cb, 0)

	deadline := time.Now().Add(3 * time.Second)
	for pid := range pids {
		h, err := windows.OpenProcess(windows.SYNCHRONIZE|windows.PROCESS_TERMINATE, false, pid)
		if err != nil {
			continue
		}
		rem := time.Until(deadline)
		if rem > 0 {
			ev, _ := windows.WaitForSingleObject(h, uint32(rem.Milliseconds()))
			if ev == uint32(windows.WAIT_TIMEOUT) {
				_ = windows.TerminateProcess(h, 0)
				_, _ = windows.WaitForSingleObject(h, 2000)
			}
		} else {
			_ = windows.TerminateProcess(h, 0)
		}
		_ = windows.CloseHandle(h)
	}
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

func extractVerifiedPayload(exePath string, size int64, expectedSHA256, stagingDir string, progress func(int, string)) error {
	if size <= 0 || len(expectedSHA256) != 64 {
		return errors.New("установщик не содержит встроенный пакет приложения")
	}
	if progress != nil {
		progress(10, "Проверка целостности пакета (SHA-256)…")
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
	if progress != nil {
		progress(25, "Распаковка файлов приложения…")
	}
	var totalUnpacked int64
	totalEntries := len(reader.File)
	for idx, entry := range reader.File {
		if progress != nil && totalEntries > 0 && idx%8 == 0 {
			pct := 25 + (idx*55)/totalEntries
			progress(pct, "Распаковка файлов приложения…")
		}
		name := entry.Name
		if strings.HasPrefix(name, "/") || strings.Contains(name, "\\") || strings.Contains(name, ":") || entry.Mode()&os.ModeSymlink != 0 {
			return errors.New("недопустимая запись в архиве установки")
		}
		parts := strings.Split(name, "/")
		if len(parts) == 0 || parts[0] != "GGStore" {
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
	if progress != nil {
		progress(84, "Проверка цифровых хешей файлов…")
	}
	exeTarget := filepath.Join(stageAbs, "GGStore.exe")
	if st, err := os.Stat(exeTarget); err != nil || st.IsDir() {
		return errors.New("в пакете отсутствует GGStore.exe")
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
		for i := 0; i < 10; i++ {
			renameErr = os.Rename(targetDir, backupDir)
			if renameErr == nil {
				break
			}
			time.Sleep(350 * time.Millisecond)
		}
		if renameErr != nil {
			return errors.New("не удалось обновить каталог установки — закройте GGStore и повторите")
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
		`$s.IconLocation = $env:GG_EXE + ',0'; ` +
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

func createShortcuts(exePath string, createDesktop bool) {
	if profile, err := os.UserHomeDir(); err == nil {
		desktop := filepath.Join(profile, "Desktop")
		_ = os.Remove(filepath.Join(desktop, "GG IPA.lnk"))
		if createDesktop {
			if info, err := os.Stat(desktop); err == nil && info.IsDir() {
				_ = createShortcut(filepath.Join(desktop, "GGStore.lnk"), exePath, "GGStore")
			}
		} else {
			_ = os.Remove(filepath.Join(desktop, "GGStore.lnk"))
		}
	}
	if appData := os.Getenv("APPDATA"); appData != "" {
		programs := filepath.Join(appData, "Microsoft", "Windows", "Start Menu", "Programs")
		_ = os.Remove(filepath.Join(programs, "GG IPA.lnk"))
		if info, err := os.Stat(programs); err == nil && info.IsDir() {
			_ = createShortcut(filepath.Join(programs, "GGStore.lnk"), exePath, "GGStore")
		}
	}
}

func registerUninstall(exePath, version string) error {
	_ = registry.DeleteKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Uninstall\GG IPA`)
	key, _, err := registry.CreateKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Uninstall\GGStore`, registry.SET_VALUE)
	if err != nil {
		return err
	}
	defer key.Close()
	_ = key.SetStringValue("DisplayName", "GGStore")
	_ = key.SetStringValue("DisplayVersion", version)
	_ = key.SetStringValue("Publisher", "GGStore")
	_ = key.SetStringValue("InstallLocation", filepath.Dir(exePath))
	_ = key.SetStringValue("DisplayIcon", exePath)
	_ = key.SetStringValue("UninstallString", fmt.Sprintf(`"%s" --uninstall`, exePath))
	_ = key.SetDWordValue("NoModify", 1)
	_ = key.SetDWordValue("NoRepair", 1)
	return nil
}

func launchInstalledApp(exePath string) error {
	cmd := exec.Command(exePath)
	cmd.Dir = filepath.Dir(exePath)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x00000008 | 0x00000200}
	return cmd.Start()
}

func performInstall(opts installOptions) (string, error) {
	size, err := strconv.ParseInt(payloadSize, 10, 64)
	if err != nil {
		return "", errors.New("некорректный размер встроенного пакета")
	}
	targetDir := opts.TargetDir
	if targetDir == "" {
		targetDir = defaultInstallDir()
	}
	targetDir, err = filepath.Abs(targetDir)
	if err != nil {
		return "", err
	}
	exePath, err := os.Executable()
	if err != nil {
		return "", err
	}
	if err := os.MkdirAll(filepath.Dir(targetDir), 0755); err != nil {
		return "", err
	}
	stagingDir := filepath.Join(filepath.Dir(targetDir), ".install-staging-"+randomHex(6))
	defer os.RemoveAll(stagingDir)

	if err := extractVerifiedPayload(exePath, size, payloadSHA256, stagingDir, opts.ProgressCallback); err != nil {
		return "", err
	}
	if opts.ProgressCallback != nil {
		opts.ProgressCallback(90, "Закрытие запущенной копии GGStore…")
	}
	stopRunningApp()
	if opts.ProgressCallback != nil {
		opts.ProgressCallback(94, "Установка файлов и создание ярлыков…")
	}
	if err := swapInstallDir(stagingDir, targetDir); err != nil {
		return "", err
	}
	if !opts.SkipSystem && opts.LegacyDir != "" {
		if absLegacy, err := filepath.Abs(opts.LegacyDir); err == nil && !strings.EqualFold(filepath.Clean(absLegacy), filepath.Clean(targetDir)) {
			if st, err := os.Stat(filepath.Join(absLegacy, "GG-IPA.exe")); err == nil && !st.IsDir() {
				_ = os.RemoveAll(absLegacy)
			}
		}
	}
	installedExe := filepath.Join(targetDir, "GGStore.exe")
	if !opts.SkipSystem {
		createShortcuts(installedExe, opts.CreateDesktop)
		_ = registerUninstall(installedExe, appVersion)
	}
	if opts.LaunchAfter {
		if err := launchInstalledApp(installedExe); err != nil {
			return installedExe, fmt.Errorf("приложение установлено, но не удалось запустить GGStore.exe: %w", err)
		}
	}
	if opts.ProgressCallback != nil {
		opts.ProgressCallback(100, "Готово!")
	}
	return installedExe, nil
}

func performUninstallExisting(existing existingInstall) error {
	stopRunningApp()
	if profile, err := os.UserHomeDir(); err == nil {
		desktop := filepath.Join(profile, "Desktop")
		_ = os.Remove(filepath.Join(desktop, "GGStore.lnk"))
		_ = os.Remove(filepath.Join(desktop, "GG IPA.lnk"))
	}
	if appData := os.Getenv("APPDATA"); appData != "" {
		programs := filepath.Join(appData, "Microsoft", "Windows", "Start Menu", "Programs")
		_ = os.Remove(filepath.Join(programs, "GGStore.lnk"))
		_ = os.Remove(filepath.Join(programs, "GG IPA.lnk"))
	}
	_ = registry.DeleteKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Uninstall\GGStore`)
	_ = registry.DeleteKey(registry.CURRENT_USER, `Software\Microsoft\Windows\CurrentVersion\Uninstall\GG IPA`)
	dirToRemove := existing.InstallDir
	if existing.IsLegacy && existing.LegacyInstallDir != "" {
		dirToRemove = existing.LegacyInstallDir
	}
	if dirToRemove != "" {
		_, errProv := os.Stat(filepath.Join(dirToRemove, "BUILD-PROVENANCE.json"))
		_, errLegacy := os.Stat(filepath.Join(dirToRemove, "GG-IPA.exe"))
		if errProv == nil || errLegacy == nil {
			if err := os.RemoveAll(dirToRemove); err != nil {
				return fmt.Errorf("не удалось удалить папку %s: %w", dirToRemove, err)
			}
		}
	}
	return nil
}

func main() {
	silent := flag.Bool("silent", false, "")
	noLaunch := flag.Bool("no-launch", false, "")
	skipSystem := flag.Bool("skip-system-integration", false, "")
	targetFlag := flag.String("target", "", "")
	flag.Parse()

	if *silent {
		_, err := performInstall(installOptions{
			TargetDir:     *targetFlag,
			CreateDesktop: true,
			LaunchAfter:   !*noLaunch,
			SkipSystem:    *skipSystem,
		})
		if err != nil {
			os.Exit(1)
		}
		return
	}

	if err := runWizard(*targetFlag, !*noLaunch, *skipSystem); err != nil {
		showError("Установка GGStore", "Не удалось завершить операцию:\n\n"+err.Error())
		os.Exit(1)
	}
}
