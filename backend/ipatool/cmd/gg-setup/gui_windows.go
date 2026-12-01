//go:build windows

package main

import (
	"fmt"
	"path/filepath"
	"runtime"
	"sync"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

var (
	user32                   = syscall.NewLazyDLL("user32.dll")
	gdi32                    = syscall.NewLazyDLL("gdi32.dll")
	shell32                  = syscall.NewLazyDLL("shell32.dll")
	ole32                    = syscall.NewLazyDLL("ole32.dll")
	dwmapi                   = syscall.NewLazyDLL("dwmapi.dll")
	kernel32                 = syscall.NewLazyDLL("kernel32.dll")
	getModuleHandleW         = kernel32.NewProc("GetModuleHandleW")
	registerClassExW         = user32.NewProc("RegisterClassExW")
	createWindowExW          = user32.NewProc("CreateWindowExW")
	defWindowProcW           = user32.NewProc("DefWindowProcW")
	getMessageW              = user32.NewProc("GetMessageW")
	translateMessage         = user32.NewProc("TranslateMessage")
	dispatchMessageW         = user32.NewProc("DispatchMessageW")
	postQuitMessage          = user32.NewProc("PostQuitMessage")
	postMessageW             = user32.NewProc("PostMessageW")
	sendMessageW             = user32.NewProc("SendMessageW")
	destroyWindow            = user32.NewProc("DestroyWindow")
	showWindow               = user32.NewProc("ShowWindow")
	updateWindow             = user32.NewProc("UpdateWindow")
	invalidateRect           = user32.NewProc("InvalidateRect")
	beginPaint               = user32.NewProc("BeginPaint")
	endPaint                 = user32.NewProc("EndPaint")
	fillRect                 = user32.NewProc("FillRect")
	frameRect                = user32.NewProc("FrameRect")
	drawTextW                = user32.NewProc("DrawTextW")
	drawIconEx               = user32.NewProc("DrawIconEx")
	loadImageW               = user32.NewProc("LoadImageW")
	loadCursorW              = user32.NewProc("LoadCursorW")
	getSystemMetrics         = user32.NewProc("GetSystemMetrics")
	getDpiForWindow          = user32.NewProc("GetDpiForWindow")
	getWindowTextLengthW     = user32.NewProc("GetWindowTextLengthW")
	getWindowTextW           = user32.NewProc("GetWindowTextW")
	setWindowTextW           = user32.NewProc("SetWindowTextW")
	enableWindow             = user32.NewProc("EnableWindow")
	enumWindows              = user32.NewProc("EnumWindows")
	getWindowThreadProcessId = user32.NewProc("GetWindowThreadProcessId")
	messageBoxW              = user32.NewProc("MessageBoxW")
	createSolidBrush         = gdi32.NewProc("CreateSolidBrush")
	createPen                = gdi32.NewProc("CreatePen")
	selectObject             = gdi32.NewProc("SelectObject")
	deleteObject             = gdi32.NewProc("DeleteObject")
	roundRect                = gdi32.NewProc("RoundRect")
	setBkMode                = gdi32.NewProc("SetBkMode")
	setTextColor             = gdi32.NewProc("SetTextColor")
	createFontW              = gdi32.NewProc("CreateFontW")
	shBrowseForFolderW       = shell32.NewProc("SHBrowseForFolderW")
	shGetPathFromIDListW     = shell32.NewProc("SHGetPathFromIDListW")
	coTaskMemFree            = ole32.NewProc("CoTaskMemFree")
	dwmSetWindowAttribute    = dwmapi.NewProc("DwmSetWindowAttribute")
)

const (
	wsOverlapped  = 0x00000000
	wsCaption     = 0x00C00000
	wsSysMenu     = 0x00080000
	wsMinimizeBox = 0x00020000
	wsChild       = 0x40000000
	wsVisible     = 0x10000000
	wsTabStop     = 0x00010000
	wsBorder      = 0x00800000
	esAutoHScroll = 0x0080
	bsOwnerDraw   = 0x0000000B
	bsAutoCheck   = 0x00000003
	bmGetCheck    = 0x00F0
	bmSetCheck    = 0x00F1
	wmCreate      = 0x0001
	wmDestroy     = 0x0002
	wmPaint       = 0x000F
	wmClose       = 0x0010
	wmSetFont     = 0x0030
	wmDrawItem    = 0x002B
	wmCommand     = 0x0111
	wmCtlEdit     = 0x0133
	wmCtlBtn      = 0x0135
	wmCtlStatic   = 0x0138
	wmAppProgress = 0x8001
	wmAppDone     = 0x8002
	swShow        = 5
	swHide        = 0

	idEditDir    = 101
	idBtnBrowse  = 102
	idChkDesktop = 103
	idChkLaunch  = 104
	idBtnPrimary = 105
	idBtnRemove  = 106
	idBtnCancel  = 107
	idLblTitle   = 108
	idLblSub     = 109
	idLblFolder  = 110
	idLblStatus  = 111
)

type rect struct{ Left, Top, Right, Bottom int32 }
type point struct{ X, Y int32 }
type wndClassExW struct {
	Size, Style         uint32
	WndProc             uintptr
	ClsExtra, WndExtra  int32
	Instance, Icon, Cur uintptr
	Bg                  uintptr
	MenuName, ClassName *uint16
	IconSm              uintptr
}
type msg struct {
	Hwnd    uintptr
	Message uint32
	WParam  uintptr
	LParam  uintptr
	Time    uint32
	Pt      point
}
type paintStruct struct {
	Hdc        uintptr
	Erase      int32
	RcPaint    rect
	Restore    int32
	IncUpdate  int32
	RgbReserve [32]byte
}
type drawItemStruct struct {
	CtlType, CtlID, ItemID, ItemAction, ItemState uint32
	HwndItem, Hdc                                 uintptr
	RcItem                                        rect
	ItemData                                      uintptr
}
type browseInfoW struct {
	HwndOwner, PidlRoot uintptr
	DisplayName, Title  *uint16
	Flags               uint32
	Fn, LParam          uintptr
	Image               int32
}

type wizardState struct {
	mu           sync.Mutex
	hwnd         uintptr
	hIcon        uintptr
	dpi          int32
	existing     existingInstall
	allowLaunch  bool
	skipSystem   bool
	page         int // 0=setup, 1=working, 2=done, 3=error
	progress     int
	statusText   string
	installedExe string
	launchAfter  bool
	isUninstall  bool
	titleFont    uintptr
	subFont      uintptr
	uiFont       uintptr
	btnFont      uintptr
	brushBg      uintptr
	brushCard    uintptr
	brushEdit    uintptr

	ctlTitle, ctlSub, ctlFolderLbl, ctlEdit, ctlBrowse uintptr
	ctlChkDesk, ctlChkLaunch, ctlStatus                uintptr
	ctlPrimary, ctlRemove, ctlCancel                   uintptr
}

var activeWiz *wizardState

func showError(title, text string) {
	t, _ := syscall.UTF16PtrFromString(title)
	m, _ := syscall.UTF16PtrFromString(text)
	_, _, _ = messageBoxW.Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), 0x10)
}

func (w *wizardState) sc(px int32) int32 {
	if w.dpi <= 0 {
		return px
	}
	return (px*w.dpi + 48) / 96
}

func (w *wizardState) makeFont(pt int32, bold bool) uintptr {
	weight := int32(400)
	if bold {
		weight = 600
	}
	h := -((pt * w.dpi) / 72)
	face, _ := syscall.UTF16PtrFromString("Segoe UI")
	f, _, _ := createFontW.Call(uintptr(h), 0, 0, 0, uintptr(weight), 0, 0, 0, 1, 0, 0, 5, 0, uintptr(unsafe.Pointer(face)))
	return f
}

func setCtlText(hwnd uintptr, text string) {
	p, _ := syscall.UTF16PtrFromString(text)
	_, _, _ = setWindowTextW.Call(hwnd, uintptr(unsafe.Pointer(p)))
}

func getCtlText(hwnd uintptr) string {
	n, _, _ := getWindowTextLengthW.Call(hwnd)
	buf := make([]uint16, n+2)
	_, _, _ = getWindowTextW.Call(hwnd, uintptr(unsafe.Pointer(&buf[0])), uintptr(len(buf)))
	return syscall.UTF16ToString(buf)
}

func createChild(class, text string, style uint32, x, y, width, height int32, parent uintptr, id uintptr, inst uintptr) uintptr {
	c, _ := syscall.UTF16PtrFromString(class)
	t, _ := syscall.UTF16PtrFromString(text)
	h, _, _ := createWindowExW.Call(0, uintptr(unsafe.Pointer(c)), uintptr(unsafe.Pointer(t)),
		uintptr(wsChild|wsVisible|style), uintptr(x), uintptr(y), uintptr(width), uintptr(height),
		parent, id, inst, 0)
	return h
}

func setFont(hwnd, font uintptr) {
	_, _, _ = sendMessageW.Call(hwnd, wmSetFont, font, 1)
}

func showCtl(hwnd uintptr, visible bool) {
	cmd := uintptr(swHide)
	if visible {
		cmd = swShow
	}
	_, _, _ = showWindow.Call(hwnd, cmd)
}

func (w *wizardState) applyPage() {
	setup := w.page == 0
	working := w.page == 1
	done := w.page >= 2

	showCtl(w.ctlFolderLbl, setup)
	showCtl(w.ctlEdit, setup)
	showCtl(w.ctlBrowse, setup)
	showCtl(w.ctlChkDesk, setup)
	showCtl(w.ctlChkLaunch, setup && w.allowLaunch)
	showCtl(w.ctlStatus, working)
	showCtl(w.ctlRemove, setup && w.existing.Found)
	showCtl(w.ctlCancel, setup)

	if setup {
		if w.existing.Found {
			ver := w.existing.InstalledVersion
			if ver == "" {
				ver = "предыдущая"
			}
			setCtlText(w.ctlTitle, "GGStore уже установлен")
			setCtlText(w.ctlSub, fmt.Sprintf("Найдена версия %s. Обновим до %s, сохранив ваш Apple Account и библиотеку.", ver, appVersion))
			setCtlText(w.ctlPrimary, "Обновить")
		} else {
			setCtlText(w.ctlTitle, fmt.Sprintf("Установка GGStore %s", appVersion))
			setCtlText(w.ctlSub, "Приложения из вашего Apple Account — на iPhone. Установка без прав администратора.")
			setCtlText(w.ctlPrimary, "Установить")
		}
		_, _, _ = enableWindow.Call(w.ctlPrimary, 1)
		showCtl(w.ctlPrimary, true)
	} else if working {
		if w.isUninstall {
			setCtlText(w.ctlTitle, "Удаление GGStore…")
			setCtlText(w.ctlSub, "Удаляем программу и ярлыки. Ваши файлы Apple Account остаются в безопасности.")
		} else {
			setCtlText(w.ctlTitle, fmt.Sprintf("Установка GGStore %s…", appVersion))
			setCtlText(w.ctlSub, "Проверяем подлинность файлов и подготавливаем программу к работе.")
		}
		showCtl(w.ctlPrimary, false)
	} else if done {
		if w.page == 2 {
			if w.isUninstall {
				setCtlText(w.ctlTitle, "GGStore удалён")
				setCtlText(w.ctlSub, "Программа и ярлыки успешно удалены с этого компьютера.")
				setCtlText(w.ctlPrimary, "Закрыть")
			} else {
				setCtlText(w.ctlTitle, fmt.Sprintf("GGStore %s установлен", appVersion))
				setCtlText(w.ctlSub, "Всё готово к работе. Вы можете сразу открыть приложение.")
				if w.allowLaunch {
					setCtlText(w.ctlPrimary, "Открыть GGStore")
				} else {
					setCtlText(w.ctlPrimary, "Готово")
				}
			}
		} else {
			setCtlText(w.ctlTitle, "Не удалось завершить")
			setCtlText(w.ctlSub, w.statusText)
			setCtlText(w.ctlPrimary, "Закрыть")
		}
		_, _, _ = enableWindow.Call(w.ctlPrimary, 1)
		showCtl(w.ctlPrimary, true)
	}
	_, _, _ = invalidateRect.Call(w.hwnd, 0, 1)
}

func (w *wizardState) browseFolder() {
	title, _ := syscall.UTF16PtrFromString("Выберите папку для установки GGStore")
	buf := make([]uint16, 260)
	bi := browseInfoW{
		HwndOwner:   w.hwnd,
		DisplayName: &buf[0],
		Title:       title,
		Flags:       0x0041, // BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE
	}
	pidl, _, _ := shBrowseForFolderW.Call(uintptr(unsafe.Pointer(&bi)))
	if pidl != 0 {
		defer coTaskMemFree.Call(pidl)
		pathBuf := make([]uint16, 32768)
		ok, _, _ := shGetPathFromIDListW.Call(pidl, uintptr(unsafe.Pointer(&pathBuf[0])))
		if ok != 0 {
			picked := syscall.UTF16ToString(pathBuf)
			if filepath.Base(picked) != "GGStore" && filepath.Base(picked) != "App" {
				picked = filepath.Join(picked, "GGStore")
			}
			setCtlText(w.ctlEdit, picked)
		}
	}
}

func (w *wizardState) startInstall() {
	targetDir := getCtlText(w.ctlEdit)
	deskChecked, _, _ := sendMessageW.Call(w.ctlChkDesk, bmGetCheck, 0, 0)
	launchChecked, _, _ := sendMessageW.Call(w.ctlChkLaunch, bmGetCheck, 0, 0)
	w.launchAfter = w.allowLaunch && launchChecked == 1
	w.isUninstall = false
	w.page = 1
	w.progress = 5
	w.statusText = "Подготовка установки…"
	setCtlText(w.ctlStatus, w.statusText)
	w.applyPage()

	go func() {
		installedExe, err := performInstall(installOptions{
			TargetDir:     targetDir,
			CreateDesktop: deskChecked == 1,
			LaunchAfter:   false,
			SkipSystem:    w.skipSystem,
			ProgressCallback: func(pct int, text string) {
				w.mu.Lock()
				w.progress = pct
				w.statusText = text
				w.mu.Unlock()
				_, _, _ = postMessageW.Call(w.hwnd, wmAppProgress, uintptr(pct), 0)
			},
		})
		w.mu.Lock()
		w.installedExe = installedExe
		if err != nil {
			w.statusText = err.Error()
		}
		w.mu.Unlock()
		ok := uintptr(1)
		if err != nil {
			ok = 0
		}
		_, _, _ = postMessageW.Call(w.hwnd, wmAppDone, ok, 0)
	}()
}

func (w *wizardState) startUninstall() {
	w.isUninstall = true
	w.page = 1
	w.progress = 35
	w.statusText = "Удаление GGStore…"
	setCtlText(w.ctlStatus, w.statusText)
	w.applyPage()

	go func() {
		err := performUninstallExisting(w.existing)
		w.mu.Lock()
		if err != nil {
			w.statusText = err.Error()
		}
		w.mu.Unlock()
		ok := uintptr(1)
		if err != nil {
			ok = 0
		}
		_, _, _ = postMessageW.Call(w.hwnd, wmAppDone, ok, 0)
	}()
}

func wndProc(hwnd, message, wParam, lParam uintptr) uintptr {
	w := activeWiz
	if w == nil {
		r, _, _ := defWindowProcW.Call(hwnd, message, wParam, lParam)
		return r
	}
	switch message {
	case wmCreate:
		w.hwnd = hwnd
		dpi, _, _ := getDpiForWindow.Call(hwnd)
		if dpi == 0 {
			dpi = 96
		}
		w.dpi = int32(dpi)
		dark := int32(1)
		_, _, _ = dwmSetWindowAttribute.Call(hwnd, 20, uintptr(unsafe.Pointer(&dark)), 4)

		w.titleFont = w.makeFont(14, true)
		w.subFont = w.makeFont(9, false)
		w.uiFont = w.makeFont(9, false)
		w.btnFont = w.makeFont(9, true)
		w.brushBg, _, _ = createSolidBrush.Call(0x00161414)
		w.brushCard, _, _ = createSolidBrush.Call(0x00221e1e)
		w.brushEdit, _, _ = createSolidBrush.Call(0x001b1818)

		inst, _, _ := getModuleHandleW.Call(0)
		w.hIcon, _, _ = loadImageW.Call(inst, 1, 1 /* IMAGE_ICON */, uintptr(w.sc(48)), uintptr(w.sc(48)), 0)

		w.ctlTitle = createChild("STATIC", "", 0, w.sc(84), w.sc(26), w.sc(440), w.sc(28), hwnd, idLblTitle, inst)
		setFont(w.ctlTitle, w.titleFont)
		w.ctlSub = createChild("STATIC", "", 0, w.sc(84), w.sc(56), w.sc(444), w.sc(40), hwnd, idLblSub, inst)
		setFont(w.ctlSub, w.subFont)

		w.ctlFolderLbl = createChild("STATIC", "Папка установки:", 0, w.sc(28), w.sc(126), w.sc(200), w.sc(20), hwnd, idLblFolder, inst)
		setFont(w.ctlFolderLbl, w.uiFont)
		w.ctlEdit = createChild("EDIT", w.existing.InstallDir, wsBorder|wsTabStop|esAutoHScroll, w.sc(28), w.sc(150), w.sc(406), w.sc(30), hwnd, idEditDir, inst)
		setFont(w.ctlEdit, w.uiFont)
		w.ctlBrowse = createChild("BUTTON", "Обзор…", bsOwnerDraw|wsTabStop, w.sc(442), w.sc(150), w.sc(90), w.sc(30), hwnd, idBtnBrowse, inst)
		setFont(w.ctlBrowse, w.uiFont)

		w.ctlChkDesk = createChild("BUTTON", "Создать ярлык на рабочем столе", bsAutoCheck|wsTabStop, w.sc(28), w.sc(198), w.sc(320), w.sc(24), hwnd, idChkDesktop, inst)
		setFont(w.ctlChkDesk, w.uiFont)
		_, _, _ = sendMessageW.Call(w.ctlChkDesk, bmSetCheck, 1, 0)

		w.ctlChkLaunch = createChild("BUTTON", "Запустить GGStore после установки", bsAutoCheck|wsTabStop, w.sc(28), w.sc(228), w.sc(320), w.sc(24), hwnd, idChkLaunch, inst)
		setFont(w.ctlChkLaunch, w.uiFont)
		_, _, _ = sendMessageW.Call(w.ctlChkLaunch, bmSetCheck, 1, 0)

		w.ctlStatus = createChild("STATIC", "", 0, w.sc(28), w.sc(150), w.sc(504), w.sc(24), hwnd, idLblStatus, inst)
		setFont(w.ctlStatus, w.uiFont)

		w.ctlRemove = createChild("BUTTON", "Удалить", bsOwnerDraw|wsTabStop, w.sc(28), w.sc(322), w.sc(104), w.sc(36), hwnd, idBtnRemove, inst)
		setFont(w.ctlRemove, w.uiFont)
		w.ctlCancel = createChild("BUTTON", "Отмена", bsOwnerDraw|wsTabStop, w.sc(296), w.sc(322), w.sc(104), w.sc(36), hwnd, idBtnCancel, inst)
		setFont(w.ctlCancel, w.uiFont)
		w.ctlPrimary = createChild("BUTTON", "Установить", bsOwnerDraw|wsTabStop, w.sc(410), w.sc(322), w.sc(122), w.sc(36), hwnd, idBtnPrimary, inst)
		setFont(w.ctlPrimary, w.btnFont)

		w.applyPage()
		return 0

	case wmCtlStatic, wmCtlBtn:
		_, _, _ = setBkMode.Call(wParam, 1 /* TRANSPARENT */)
		if lParam == w.ctlSub || lParam == w.ctlFolderLbl || lParam == w.ctlStatus {
			_, _, _ = setTextColor.Call(wParam, 0x00AAA1A1)
		} else {
			_, _, _ = setTextColor.Call(wParam, 0x00F7F2F2)
		}
		return w.brushBg

	case wmCtlEdit:
		_, _, _ = setBkMode.Call(wParam, 2 /* OPAQUE */)
		_, _, _ = setTextColor.Call(wParam, 0x00F7F2F2)
		return w.brushEdit

	case wmDrawItem:
		var dis drawItemStruct
		if lParam == 0 || windows.ReadProcessMemory(windows.CurrentProcess(), lParam, (*byte)(unsafe.Pointer(&dis)), unsafe.Sizeof(dis), nil) != nil {
			return 0
		}
		bg := uintptr(0x00322C2C)
		if dis.CtlID == idBtnPrimary {
			bg = 0x00FF840A
			if w.page == 3 || (w.page == 2 && w.isUninstall) {
				bg = 0x00322C2C
			} else if dis.ItemState&1 != 0 {
				bg = 0x00DF7000
			}
		} else if dis.CtlID == idBtnRemove {
			bg = 0x00332424
		}
		br, _, _ := createSolidBrush.Call(bg)
		pen, _, _ := createPen.Call(0, 1, bg)
		oldBr, _, _ := selectObject.Call(dis.Hdc, br)
		oldPen, _, _ := selectObject.Call(dis.Hdc, pen)
		r := w.sc(8)
		_, _, _ = roundRect.Call(dis.Hdc, uintptr(dis.RcItem.Left), uintptr(dis.RcItem.Top), uintptr(dis.RcItem.Right), uintptr(dis.RcItem.Bottom), uintptr(r), uintptr(r))
		_, _, _ = selectObject.Call(dis.Hdc, oldBr)
		_, _, _ = selectObject.Call(dis.Hdc, oldPen)
		_, _, _ = deleteObject.Call(br)
		_, _, _ = deleteObject.Call(pen)

		_, _, _ = setBkMode.Call(dis.Hdc, 1)
		if dis.CtlID == idBtnRemove {
			_, _, _ = setTextColor.Call(dis.Hdc, 0x005A5AFF)
		} else {
			_, _, _ = setTextColor.Call(dis.Hdc, 0x00FFFFFF)
		}
		label := getCtlText(dis.HwndItem)
		lp, _ := syscall.UTF16PtrFromString(label)
		rc := dis.RcItem
		_, _, _ = drawTextW.Call(dis.Hdc, uintptr(unsafe.Pointer(lp)), ^uintptr(0), uintptr(unsafe.Pointer(&rc)), 0x25 /* DT_CENTER|DT_VCENTER|DT_SINGLELINE */)
		return 1

	case wmPaint:
		var ps paintStruct
		hdc, _, _ := beginPaint.Call(hwnd, uintptr(unsafe.Pointer(&ps)))
		_, _, _ = fillRect.Call(hdc, uintptr(unsafe.Pointer(&ps.RcPaint)), w.brushBg)
		// Paint top brand icon
		if w.hIcon != 0 {
			_, _, _ = drawIconEx.Call(hdc, uintptr(w.sc(24)), uintptr(w.sc(24)), w.hIcon, uintptr(w.sc(48)), uintptr(w.sc(48)), 0, 0, 3)
		}
		// Paint divider line
		divRc := rect{Left: w.sc(28), Top: w.sc(108), Right: w.sc(532), Bottom: w.sc(109)}
		divBr, _, _ := createSolidBrush.Call(0x00302A2A)
		_, _, _ = fillRect.Call(hdc, uintptr(unsafe.Pointer(&divRc)), divBr)
		_, _, _ = deleteObject.Call(divBr)
		// Paint progress bar on working page
		if w.page == 1 {
			w.mu.Lock()
			pct := w.progress
			w.mu.Unlock()
			track := rect{Left: w.sc(28), Top: w.sc(184), Right: w.sc(532), Bottom: w.sc(194)}
			trBr, _, _ := createSolidBrush.Call(0x00322C2C)
			_, _, _ = fillRect.Call(hdc, uintptr(unsafe.Pointer(&track)), trBr)
			_, _, _ = deleteObject.Call(trBr)
			if pct > 0 {
				if pct > 100 {
					pct = 100
				}
				fillW := ((track.Right - track.Left) * int32(pct)) / 100
				fill := rect{Left: track.Left, Top: track.Top, Right: track.Left + fillW, Bottom: track.Bottom}
				flBr, _, _ := createSolidBrush.Call(0x00FF840A)
				_, _, _ = fillRect.Call(hdc, uintptr(unsafe.Pointer(&fill)), flBr)
				_, _, _ = deleteObject.Call(flBr)
			}
		}
		_, _, _ = endPaint.Call(hwnd, uintptr(unsafe.Pointer(&ps)))
		return 0

	case wmCommand:
		id := uint16(wParam & 0xFFFF)
		switch id {
		case idBtnBrowse:
			w.browseFolder()
		case idBtnCancel:
			if w.page == 0 {
				_, _, _ = destroyWindow.Call(hwnd)
			}
		case idBtnRemove:
			if w.page == 0 && w.existing.Found {
				w.startUninstall()
			}
		case idBtnPrimary:
			if w.page == 0 {
				w.startInstall()
			} else if w.page >= 2 {
				if w.page == 2 && !w.isUninstall && w.allowLaunch && w.installedExe != "" {
					_ = launchInstalledApp(w.installedExe)
				}
				_, _, _ = destroyWindow.Call(hwnd)
			}
		}
		return 0

	case wmAppProgress:
		w.mu.Lock()
		text := w.statusText
		w.mu.Unlock()
		setCtlText(w.ctlStatus, text)
		barRc := rect{Left: w.sc(28), Top: w.sc(180), Right: w.sc(532), Bottom: w.sc(200)}
		_, _, _ = invalidateRect.Call(hwnd, uintptr(unsafe.Pointer(&barRc)), 0)
		return 0

	case wmAppDone:
		if wParam == 1 {
			w.page = 2
			w.progress = 100
		} else {
			w.page = 3
		}
		w.applyPage()
		return 0

	case wmClose:
		if w.page == 1 {
			return 0 // Do not interrupt active install/swap
		}
		_, _, _ = destroyWindow.Call(hwnd)
		return 0

	case wmDestroy:
		_, _, _ = postQuitMessage.Call(0)
		return 0
	}
	r, _, _ := defWindowProcW.Call(hwnd, message, wParam, lParam)
	return r
}

func runWizard(targetOverride string, allowLaunch, skipSystem bool) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	existing := detectExistingInstall()
	if targetOverride != "" {
		existing.InstallDir = targetOverride
	}
	activeWiz = &wizardState{
		dpi:         96,
		existing:    existing,
		allowLaunch: allowLaunch,
		skipSystem:  skipSystem,
	}

	inst, _, _ := getModuleHandleW.Call(0)
	clsName, _ := syscall.UTF16PtrFromString("GGStoreSetupWindow")
	icon, _, _ := loadImageW.Call(inst, 1, 1, 0, 0, 0x0040 /* LR_DEFAULTSIZE */)
	cur, _, _ := loadCursorW.Call(0, 32512 /* IDC_ARROW */)

	wc := wndClassExW{
		Size:      uint32(unsafe.Sizeof(wndClassExW{})),
		WndProc:   syscall.NewCallback(wndProc),
		Instance:  inst,
		Icon:      icon,
		IconSm:    icon,
		Cur:       cur,
		Bg:        0,
		ClassName: clsName,
	}
	atom, _, err := registerClassExW.Call(uintptr(unsafe.Pointer(&wc)))
	if atom == 0 {
		return err
	}

	sw, _, _ := getSystemMetrics.Call(0)
	sh, _, _ := getSystemMetrics.Call(1)
	winW, winH := int32(564), int32(408)
	x := (int32(sw) - winW) / 2
	y := (int32(sh) - winH) / 2

	title, _ := syscall.UTF16PtrFromString("Установка GGStore")
	style := uintptr(wsOverlapped | wsCaption | wsSysMenu | wsMinimizeBox)
	hwnd, _, err := createWindowExW.Call(0x00010000 /* WS_EX_CONTROLPARENT */, uintptr(unsafe.Pointer(clsName)),
		uintptr(unsafe.Pointer(title)), style, uintptr(x), uintptr(y), uintptr(winW), uintptr(winH),
		0, 0, inst, 0)
	if hwnd == 0 {
		return err
	}
	_, _, _ = showWindow.Call(hwnd, swShow)
	_, _, _ = updateWindow.Call(hwnd)

	var m msg
	for {
		r, _, _ := getMessageW.Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(r) <= 0 {
			break
		}
		_, _, _ = translateMessage.Call(uintptr(unsafe.Pointer(&m)))
		_, _, _ = dispatchMessageW.Call(uintptr(unsafe.Pointer(&m)))
	}
	return nil
}
