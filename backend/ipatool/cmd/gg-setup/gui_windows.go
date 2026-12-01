//go:build windows

package main

import (
	"fmt"
	"math"
	"path/filepath"
	"runtime"
	"sync"
	"syscall"
	"unsafe"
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
	getClientRect            = user32.NewProc("GetClientRect")
	setWindowPos             = user32.NewProc("SetWindowPos")
	adjustWindowRectExForDpi = user32.NewProc("AdjustWindowRectExForDpi")
	adjustWindowRectEx       = user32.NewProc("AdjustWindowRectEx")
	systemParametersInfoW    = user32.NewProc("SystemParametersInfoW")
	setProcessDpiCtx         = user32.NewProc("SetProcessDpiAwarenessContext")
	trackMouseEvent          = user32.NewProc("TrackMouseEvent")
	setCursor                = user32.NewProc("SetCursor")
	setCapture               = user32.NewProc("SetCapture")
	releaseCapture           = user32.NewProc("ReleaseCapture")
	setFocus                 = user32.NewProc("SetFocus")
	getFocus                 = user32.NewProc("GetFocus")
	drawTextW                = user32.NewProc("DrawTextW")
	drawIconEx               = user32.NewProc("DrawIconEx")
	loadImageW               = user32.NewProc("LoadImageW")
	loadCursorW              = user32.NewProc("LoadCursorW")
	getSystemMetrics         = user32.NewProc("GetSystemMetrics")
	getDpiForWindow          = user32.NewProc("GetDpiForWindow")
	getWindowTextLengthW     = user32.NewProc("GetWindowTextLengthW")
	getWindowTextW           = user32.NewProc("GetWindowTextW")
	setWindowTextW           = user32.NewProc("SetWindowTextW")
	enumWindows              = user32.NewProc("EnumWindows")
	getWindowThreadProcessId = user32.NewProc("GetWindowThreadProcessId")
	messageBoxW              = user32.NewProc("MessageBoxW")
	createCompatibleDC       = gdi32.NewProc("CreateCompatibleDC")
	deleteDC                 = gdi32.NewProc("DeleteDC")
	createCompatibleBitmap   = gdi32.NewProc("CreateCompatibleBitmap")
	setDIBitsToDevice        = gdi32.NewProc("SetDIBitsToDevice")
	bitBlt                   = gdi32.NewProc("BitBlt")
	createSolidBrush         = gdi32.NewProc("CreateSolidBrush")
	selectObject             = gdi32.NewProc("SelectObject")
	deleteObject             = gdi32.NewProc("DeleteObject")
	setBkMode                = gdi32.NewProc("SetBkMode")
	setBkColor               = gdi32.NewProc("SetBkColor")
	setTextColor             = gdi32.NewProc("SetTextColor")
	createFontW              = gdi32.NewProc("CreateFontW")
	shBrowseForFolderW       = shell32.NewProc("SHBrowseForFolderW")
	shGetPathFromIDListW     = shell32.NewProc("SHGetPathFromIDListW")
	coTaskMemFree            = ole32.NewProc("CoTaskMemFree")
	dwmSetWindowAttribute    = dwmapi.NewProc("DwmSetWindowAttribute")
)

const (
	wsOverlapped    = 0x00000000
	wsCaption       = 0x00C00000
	wsSysMenu       = 0x00080000
	wsMinimizeBox   = 0x00020000
	wsChild         = 0x40000000
	wsVisible       = 0x10000000
	wsTabStop       = 0x00010000
	wsExControlPrnt = 0x00010000
	esAutoHScroll   = 0x0080

	wmCreate      = 0x0001
	wmDestroy     = 0x0002
	wmPaint       = 0x000F
	wmClose       = 0x0010
	wmEraseBkgnd  = 0x0014
	wmSetCursor   = 0x0020
	wmSetFont     = 0x0030
	wmKeyDown     = 0x0100
	wmCommand     = 0x0111
	wmCtlEdit     = 0x0133
	wmMouseMove   = 0x0200
	wmLButtonDown = 0x0201
	wmLButtonUp   = 0x0202
	wmDpiChanged  = 0x02E0
	wmMouseLeave  = 0x02A3
	wmAppProgress = 0x8001
	wmAppDone     = 0x8002

	swShow      = 5
	swHide      = 0
	srcCopy     = 0x00CC0020
	spiWorkArea = 0x0030

	enSetFocus  = 0x0100
	enKillFocus = 0x0200

	vkReturn = 0x0D
	vkEscape = 0x1B

	idEditDir = 101

	logicalClientW = 560
	logicalClientH = 420
)

type hitID int

const (
	hitNone hitID = iota
	hitInput
	hitBrowse
	hitChkDesk
	hitChkLaunch
	hitRemove
	hitCancel
	hitPrimary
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
type browseInfoW struct {
	HwndOwner, PidlRoot uintptr
	DisplayName, Title  *uint16
	Flags               uint32
	Fn, LParam          uintptr
	Image               int32
}
type trackMouseEvt struct {
	CbSize      uint32
	DwFlags     uint32
	HwndTrack   uintptr
	DwHoverTime uint32
}
type bitmapInfoHeader struct {
	BiSize          uint32
	BiWidth         int32
	BiHeight        int32
	BiPlanes        uint16
	BiBitCount      uint16
	BiCompression   uint32
	BiSizeImage     uint32
	BiXPelsPerMeter int32
	BiYPelsPerMeter int32
	BiClrUsed       uint32
	BiClrImportant  uint32
}
type bitmapInfo struct {
	BmiHeader bitmapInfoHeader
	BmiColors [1]uint32
}

type rgb struct{ r, g, b uint8 }

var (
	colBg           = rgb{0x14, 0x14, 0x16}
	colCard         = rgb{0x1D, 0x1D, 0x22}
	colCardBorder   = rgb{0x30, 0x30, 0x38}
	colWell         = rgb{0x26, 0x26, 0x2C}
	colWellBorder   = rgb{0x3C, 0x3C, 0x46}
	colIconBg       = rgb{0x09, 0x09, 0x0B}
	colDivider      = rgb{0x2C, 0x2C, 0x34}
	colTrack        = rgb{0x2B, 0x2B, 0x33}
	colBlue         = rgb{0x0A, 0x84, 0xFF}
	colBlueHover    = rgb{0x29, 0x97, 0xFF}
	colBluePress    = rgb{0x00, 0x6F, 0xDE}
	colSecBtn       = rgb{0x2B, 0x2B, 0x32}
	colSecBtnHover  = rgb{0x37, 0x37, 0x40}
	colSecBtnPress  = rgb{0x23, 0x23, 0x29}
	colSecBorder    = rgb{0x3F, 0x3F, 0x4A}
	colDangerBg     = rgb{0x2B, 0x19, 0x1B}
	colDangerHover  = rgb{0x3A, 0x20, 0x23}
	colDangerPress  = rgb{0x24, 0x14, 0x16}
	colDangerBorder = rgb{0x5A, 0x2A, 0x2F}
	colGreen        = rgb{0x30, 0xD1, 0x58}
	colGreenBg      = rgb{0x18, 0x36, 0x24}
	colRed          = rgb{0xFF, 0x45, 0x3A}
	colRedBg        = rgb{0x3B, 0x1C, 0x1E}
	colWhite        = rgb{0xFF, 0xFF, 0xFF}
)

type canvas struct {
	w, h int32
	pix  []byte // BGRA top-down
}

func newCanvas(w, h int32, bg rgb) *canvas {
	c := &canvas{w: w, h: h, pix: make([]byte, int(w)*int(h)*4)}
	for i := 0; i < len(c.pix); i += 4 {
		c.pix[i] = bg.b
		c.pix[i+1] = bg.g
		c.pix[i+2] = bg.r
		c.pix[i+3] = 255
	}
	return c
}

func (c *canvas) blend(x, y int32, col rgb, alpha float64) {
	if alpha <= 0 || x < 0 || y < 0 || x >= c.w || y >= c.h {
		return
	}
	if alpha > 1 {
		alpha = 1
	}
	idx := (int(y)*int(c.w) + int(x)) * 4
	if alpha >= 0.999 {
		c.pix[idx] = col.b
		c.pix[idx+1] = col.g
		c.pix[idx+2] = col.r
		return
	}
	inv := 1 - alpha
	c.pix[idx] = uint8(float64(c.pix[idx])*inv + float64(col.b)*alpha + 0.5)
	c.pix[idx+1] = uint8(float64(c.pix[idx+1])*inv + float64(col.g)*alpha + 0.5)
	c.pix[idx+2] = uint8(float64(c.pix[idx+2])*inv + float64(col.r)*alpha + 0.5)
}

func roundedRectSDF(px, py, x0, y0, x1, y1, r float64) float64 {
	cx := (x0 + x1) * 0.5
	cy := (y0 + y1) * 0.5
	hw := (x1-x0)*0.5 - r
	hh := (y1-y0)*0.5 - r
	if hw < 0 {
		hw = 0
	}
	if hh < 0 {
		hh = 0
	}
	dx := math.Abs(px-cx) - hw
	dy := math.Abs(py-cy) - hh
	ax := math.Max(dx, 0)
	ay := math.Max(dy, 0)
	outside := math.Hypot(ax, ay)
	inside := math.Min(math.Max(dx, dy), 0)
	return outside + inside - r
}

func clampCov(d float64) float64 {
	if d <= -0.75 {
		return 1
	}
	if d >= 0.75 {
		return 0
	}
	return 0.5 - d/1.5
}

func (c *canvas) fillRoundedRect(x0, y0, x1, y1, r int32, fill rgb) {
	c.drawRoundedBox(x0, y0, x1, y1, r, fill, fill, 0)
}

func (c *canvas) drawRoundedBox(x0, y0, x1, y1, r int32, fill, border rgb, borderPx float64) {
	if x1 <= x0 || y1 <= y0 {
		return
	}
	maxR := math.Min(float64(x1-x0), float64(y1-y0)) * 0.5
	rad := math.Min(float64(r), maxR)
	sx := maxI32(0, x0-2)
	ex := minI32(c.w-1, x1+2)
	sy := maxI32(0, y0-2)
	ey := minI32(c.h-1, y1+2)
	fx0, fy0, fx1, fy1 := float64(x0), float64(y0), float64(x1), float64(y1)
	for y := sy; y <= ey; y++ {
		py := float64(y) + 0.5
		for x := sx; x <= ex; x++ {
			px := float64(x) + 0.5
			d := roundedRectSDF(px, py, fx0, fy0, fx1, fy1, rad)
			outerCov := clampCov(d)
			if outerCov <= 0 {
				continue
			}
			if borderPx <= 0 {
				c.blend(x, y, fill, outerCov)
				continue
			}
			innerCov := clampCov(d + borderPx)
			if innerCov >= 0.999 {
				c.blend(x, y, fill, 1)
			} else {
				c.blend(x, y, border, outerCov)
				if innerCov > 0 {
					c.blend(x, y, fill, innerCov)
				}
			}
		}
	}
}

func (c *canvas) fillRectSolid(x0, y0, x1, y1 int32, col rgb) {
	sx := maxI32(0, x0)
	ex := minI32(c.w, x1)
	sy := maxI32(0, y0)
	ey := minI32(c.h, y1)
	for y := sy; y < ey; y++ {
		for x := sx; x < ex; x++ {
			c.blend(x, y, col, 1)
		}
	}
}

func (c *canvas) fillCircleRing(cx, cy, radius, stroke float64, fill, border rgb) {
	sx := maxI32(0, int32(math.Floor(cx-radius-2)))
	ex := minI32(c.w-1, int32(math.Ceil(cx+radius+2)))
	sy := maxI32(0, int32(math.Floor(cy-radius-2)))
	ey := minI32(c.h-1, int32(math.Ceil(cy+radius+2)))
	for y := sy; y <= ey; y++ {
		py := float64(y) + 0.5
		for x := sx; x <= ex; x++ {
			px := float64(x) + 0.5
			d := math.Hypot(px-cx, py-cy) - radius
			outerCov := clampCov(d)
			if outerCov <= 0 {
				continue
			}
			innerCov := clampCov(d + stroke)
			c.blend(x, y, border, outerCov)
			if innerCov > 0 {
				c.blend(x, y, fill, innerCov)
			}
		}
	}
}

func (c *canvas) drawSegment(x1, y1, x2, y2, thickness float64, col rgb) {
	half := thickness * 0.5
	sx := maxI32(0, int32(math.Floor(math.Min(x1, x2)-half-2)))
	ex := minI32(c.w-1, int32(math.Ceil(math.Max(x1, x2)+half+2)))
	sy := maxI32(0, int32(math.Floor(math.Min(y1, y2)-half-2)))
	ey := minI32(c.h-1, int32(math.Ceil(math.Max(y1, y2)+half+2)))
	dx, dy := x2-x1, y2-y1
	lenSq := dx*dx + dy*dy
	for y := sy; y <= ey; y++ {
		py := float64(y) + 0.5
		for x := sx; x <= ex; x++ {
			px := float64(x) + 0.5
			t := 0.0
			if lenSq > 0 {
				t = ((px-x1)*dx + (py-y1)*dy) / lenSq
				if t < 0 {
					t = 0
				} else if t > 1 {
					t = 1
				}
			}
			dist := math.Hypot(px-(x1+t*dx), py-(y1+t*dy)) - half
			cov := clampCov(dist)
			if cov > 0 {
				c.blend(x, y, col, cov)
			}
		}
	}
}

func maxI32(a, b int32) int32 {
	if a > b {
		return a
	}
	return b
}

func minI32(a, b int32) int32 {
	if a < b {
		return a
	}
	return b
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

	chkDesk     bool
	chkLaunch   bool
	editFocused bool
	hover       hitID
	pressed     hitID
	tracking    bool

	titleFont uintptr
	subFont   uintptr
	secFont   uintptr
	uiFont    uintptr
	btnFont   uintptr
	hintFont  uintptr
	doneFont  uintptr
	brushEdit uintptr
	ctlEdit   uintptr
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

func (w *wizardState) scF(px float64) float64 {
	if w.dpi <= 0 {
		return px
	}
	return px * float64(w.dpi) / 96.0
}

func (w *wizardState) makeFont(ptX2 int32, weight int32) uintptr {
	// ptX2 = font size in half-points (e.g. 19 -> 9.5pt) for crisp DPI scaling.
	h := -((ptX2 * w.dpi + 72) / 144)
	face, _ := syscall.UTF16PtrFromString("Segoe UI")
	f, _, _ := createFontW.Call(uintptr(h), 0, 0, 0, uintptr(weight), 0, 0, 0, 1, 0, 0, 5 /* CLEARTYPE_QUALITY */, 0, uintptr(unsafe.Pointer(face)))
	return f
}

func (w *wizardState) initFonts() {
	for _, old := range []uintptr{w.titleFont, w.subFont, w.secFont, w.uiFont, w.btnFont, w.hintFont, w.doneFont} {
		if old != 0 {
			_, _, _ = deleteObject.Call(old)
		}
	}
	w.titleFont = w.makeFont(30, 600) // 15pt SemiBold
	w.subFont = w.makeFont(19, 400)   // 9.5pt Regular
	w.secFont = w.makeFont(19, 600)   // 9.5pt SemiBold
	w.uiFont = w.makeFont(20, 400)    // 10pt Regular
	w.btnFont = w.makeFont(20, 600)   // 10pt SemiBold
	w.hintFont = w.makeFont(17, 400)  // 8.5pt Regular
	w.doneFont = w.makeFont(25, 600)  // 12.5pt SemiBold
}

func (w *wizardState) rectLogical(x, y, width, height int32) rect {
	return rect{
		Left:   w.sc(x),
		Top:    w.sc(y),
		Right:  w.sc(x + width),
		Bottom: w.sc(y + height),
	}
}

func (w *wizardState) buttonRect(id hitID) (rect, bool) {
	switch id {
	case hitInput:
		if w.page == 0 {
			return w.rectLogical(48, 158, 364, 36), true
		}
	case hitBrowse:
		if w.page == 0 {
			return w.rectLogical(422, 158, 90, 36), true
		}
	case hitChkDesk:
		if w.page == 0 {
			return w.rectLogical(48, 226, 464, 28), true
		}
	case hitChkLaunch:
		if w.page == 0 && w.allowLaunch {
			return w.rectLogical(48, 262, 464, 28), true
		}
	case hitRemove:
		if w.page == 0 && w.existing.Found {
			return w.rectLogical(28, 356, 108, 38), true
		}
	case hitCancel:
		if w.page == 0 {
			return w.rectLogical(290, 356, 104, 38), true
		}
	case hitPrimary:
		if w.page == 0 {
			return w.rectLogical(404, 356, 128, 38), true
		}
		if w.page >= 2 {
			return w.rectLogical(364, 356, 168, 38), true
		}
	}
	return rect{}, false
}

func inRect(rc rect, x, y int32) bool {
	return x >= rc.Left && x < rc.Right && y >= rc.Top && y < rc.Bottom
}

func (w *wizardState) hitTest(x, y int32) hitID {
	for _, id := range []hitID{hitPrimary, hitCancel, hitRemove, hitBrowse, hitChkDesk, hitChkLaunch, hitInput} {
		if rc, ok := w.buttonRect(id); ok && inRect(rc, x, y) {
			return id
		}
	}
	return hitNone
}

func (w *wizardState) layoutEdit() {
	if w.ctlEdit == 0 {
		return
	}
	_, _, _ = sendMessageW.Call(w.ctlEdit, wmSetFont, w.uiFont, 0)
	if w.page != 0 {
		_, _, _ = showWindow.Call(w.ctlEdit, swHide)
		return
	}
	editH := w.sc(20)
	editY := w.sc(158) + (w.sc(36)-editH)/2 + w.sc(1)
	_, _, _ = setWindowPos.Call(w.ctlEdit, 0, uintptr(w.sc(58)), uintptr(editY), uintptr(w.sc(344)), uintptr(editH), 0x0014 /* SWP_NOZORDER|SWP_NOACTIVATE */)
	_, _, _ = showWindow.Call(w.ctlEdit, swShow)
}

func (w *wizardState) syncWindowDPI(center bool) {
	cw, ch := w.sc(logicalClientW), w.sc(logicalClientH)
	rc := rect{Left: 0, Top: 0, Right: cw, Bottom: ch}
	style := uintptr(wsOverlapped | wsCaption | wsSysMenu | wsMinimizeBox)
	if adjustWindowRectExForDpi.Find() == nil {
		_, _, _ = adjustWindowRectExForDpi.Call(uintptr(unsafe.Pointer(&rc)), style, 0, wsExControlPrnt, uintptr(w.dpi))
	} else {
		_, _, _ = adjustWindowRectEx.Call(uintptr(unsafe.Pointer(&rc)), style, 0, wsExControlPrnt)
	}
	outerW := rc.Right - rc.Left
	outerH := rc.Bottom - rc.Top

	var flags uintptr = 0x0016 // SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE
	var x, y int32
	if center {
		var wa rect
		ok, _, _ := systemParametersInfoW.Call(spiWorkArea, 0, uintptr(unsafe.Pointer(&wa)), 0)
		if ok == 0 {
			sw, _, _ := getSystemMetrics.Call(0)
			sh, _, _ := getSystemMetrics.Call(1)
			wa = rect{0, 0, int32(sw), int32(sh)}
		}
		x = wa.Left + (wa.Right-wa.Left-outerW)/2
		y = wa.Top + (wa.Bottom-wa.Top-outerH)/2
		if x < wa.Left {
			x = wa.Left
		}
		if y < wa.Top {
			y = wa.Top
		}
		flags = 0x0014 // SWP_NOZORDER | SWP_NOACTIVATE
	}
	_, _, _ = setWindowPos.Call(w.hwnd, 0, uintptr(x), uintptr(y), uintptr(outerW), uintptr(outerH), flags)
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

func drawTextRect(hdc uintptr, text string, rc rect, font uintptr, col rgb, flags uint32) {
	oldFont, _, _ := selectObject.Call(hdc, font)
	colorRef := uintptr(uint32(col.r) | (uint32(col.g) << 8) | (uint32(col.b) << 16))
	_, _, _ = setTextColor.Call(hdc, colorRef)
	lp, _ := syscall.UTF16PtrFromString(text)
	r := rc
	_, _, _ = drawTextW.Call(hdc, uintptr(unsafe.Pointer(lp)), ^uintptr(0), uintptr(unsafe.Pointer(&r)), uintptr(flags))
	_, _, _ = selectObject.Call(hdc, oldFont)
}

func (w *wizardState) headerText() (string, string) {
	switch w.page {
	case 0:
		if w.existing.Found {
			ver := w.existing.InstalledVersion
			if ver == "" {
				ver = "предыдущая"
			}
			return "GGStore уже установлен",
				fmt.Sprintf("Найдена версия %s. Обновим до %s, сохранив ваш Apple Account и библиотеку.", ver, appVersion)
		}
		return fmt.Sprintf("Установка GGStore %s", appVersion),
			"Приложения из вашего Apple Account — на iPhone.\nУстановка без прав администратора."
	case 1:
		if w.isUninstall {
			return "Удаление GGStore…", "Удаляем файлы программы и ярлыки. Ваши данные Apple Account сохраняются."
		}
		return fmt.Sprintf("Установка GGStore %s…", appVersion),
			"Проверяем подлинность пакета (SHA-256) и настраиваем приложение."
	case 2:
		if w.isUninstall {
			return "GGStore удалён", "Программа и системные ярлыки полностью удалены с этого компьютера."
		}
		return fmt.Sprintf("GGStore %s установлен", appVersion),
			"Установка завершена. Вы можете сразу открыть приложение."
	default:
		return "Не удалось завершить", "Во время операции возникла ошибка. Подробности указаны ниже."
	}
}

func (w *wizardState) primaryLabel() string {
	switch w.page {
	case 0:
		if w.existing.Found {
			return "Обновить"
		}
		return "Установить"
	case 2:
		if w.isUninstall {
			return "Закрыть"
		}
		if w.allowLaunch {
			return "Открыть GGStore"
		}
		return "Готово"
	default:
		return "Закрыть"
	}
}

func (w *wizardState) paintButtonCanvas(c *canvas, id hitID, fill, hover, press, border rgb, rad int32) {
	rc, ok := w.buttonRect(id)
	if !ok {
		return
	}
	bg := fill
	if w.pressed == id && w.hover == id {
		bg = press
	} else if w.hover == id {
		bg = hover
	}
	c.drawRoundedBox(rc.Left, rc.Top, rc.Right, rc.Bottom, rad, bg, border, w.scF(1))
}

func (w *wizardState) render() {
	var ps paintStruct
	hdc, _, _ := beginPaint.Call(w.hwnd, uintptr(unsafe.Pointer(&ps)))
	defer endPaint.Call(w.hwnd, uintptr(unsafe.Pointer(&ps)))

	var cr rect
	_, _, _ = getClientRect.Call(w.hwnd, uintptr(unsafe.Pointer(&cr)))
	cw, ch := cr.Right-cr.Left, cr.Bottom-cr.Top
	if cw <= 0 || ch <= 0 {
		return
	}

	c := newCanvas(cw, ch, colBg)
	borderPx := w.scF(1)

	// Header icon badge (58x58 rounded frame)
	iconBox := w.rectLogical(28, 24, 58, 58)
	c.drawRoundedBox(iconBox.Left, iconBox.Top, iconBox.Right, iconBox.Bottom, w.sc(14), colIconBg, colCardBorder, borderPx)

	// Main card
	card := w.rectLogical(28, 114, 504, 222)
	c.drawRoundedBox(card.Left, card.Top, card.Right, card.Bottom, w.sc(14), colCard, colCardBorder, borderPx)

	if w.page == 0 {
		// Path input well
		well, _ := w.buttonRect(hitInput)
		wellBorder := colWellBorder
		if w.editFocused {
			wellBorder = colBlue
		}
		c.drawRoundedBox(well.Left, well.Top, well.Right, well.Bottom, w.sc(9), colWell, wellBorder, borderPx)

		// Browse button
		w.paintButtonCanvas(c, hitBrowse, colSecBtn, colSecBtnHover, colSecBtnPress, colSecBorder, w.sc(9))

		// Card divider
		c.fillRectSolid(w.sc(48), w.sc(211), w.sc(512), w.sc(211)+maxI32(1, w.sc(1)), colDivider)

		// Checkboxes
		w.paintCheckbox(c, hitChkDesk, w.chkDesk)
		if w.allowLaunch {
			w.paintCheckbox(c, hitChkLaunch, w.chkLaunch)
		}

		// Uninstall & Cancel buttons
		w.paintButtonCanvas(c, hitRemove, colDangerBg, colDangerHover, colDangerPress, colDangerBorder, w.sc(9))
		w.paintButtonCanvas(c, hitCancel, colSecBtn, colSecBtnHover, colSecBtnPress, colSecBorder, w.sc(9))
		w.paintButtonCanvas(c, hitPrimary, colBlue, colBlueHover, colBluePress, colBlue, w.sc(9))
	} else if w.page == 1 {
		// Progress pill track & fill
		track := w.rectLogical(48, 218, 464, 10)
		c.fillRoundedRect(track.Left, track.Top, track.Right, track.Bottom, w.sc(5), colTrack)
		w.mu.Lock()
		pct := w.progress
		w.mu.Unlock()
		if pct < 0 {
			pct = 0
		} else if pct > 100 {
			pct = 100
		}
		if pct > 0 {
			fillW := ((track.Right - track.Left) * int32(pct)) / 100
			if fillW < w.sc(10) {
				fillW = w.sc(10)
			}
			c.fillRoundedRect(track.Left, track.Top, track.Left+fillW, track.Bottom, w.sc(5), colBlue)
		}
	} else {
		// Done or Error badge inside card
		cx := w.scF(280)
		cy := w.scF(166)
		rad := w.scF(22)
		if w.page == 2 {
			c.fillCircleRing(cx, cy, rad, w.scF(1.5), colGreenBg, colGreen)
			c.drawSegment(w.scF(270), w.scF(167), w.scF(277), w.scF(174), w.scF(2.6), colGreen)
			c.drawSegment(w.scF(277), w.scF(174), w.scF(291), w.scF(158), w.scF(2.6), colGreen)
			w.paintButtonCanvas(c, hitPrimary, colBlue, colBlueHover, colBluePress, colBlue, w.sc(9))
		} else {
			c.fillCircleRing(cx, cy, rad, w.scF(1.5), colRedBg, colRed)
			c.drawSegment(w.scF(272), w.scF(158), w.scF(288), w.scF(174), w.scF(2.6), colRed)
			c.drawSegment(w.scF(288), w.scF(158), w.scF(272), w.scF(174), w.scF(2.6), colRed)
			w.paintButtonCanvas(c, hitPrimary, colSecBtn, colSecBtnHover, colSecBtnPress, colSecBorder, w.sc(9))
		}
	}

	// Blit canvas into offscreen memory DC, draw icon & ClearType text, then BitBlt to screen
	memDC, _, _ := createCompatibleDC.Call(hdc)
	defer deleteDC.Call(memDC)
	bmp, _, _ := createCompatibleBitmap.Call(hdc, uintptr(cw), uintptr(ch))
	defer deleteObject.Call(bmp)
	oldBmp, _, _ := selectObject.Call(memDC, bmp)
	defer selectObject.Call(memDC, oldBmp)

	bmi := bitmapInfo{
		BmiHeader: bitmapInfoHeader{
			BiSize:     uint32(unsafe.Sizeof(bitmapInfoHeader{})),
			BiWidth:    cw,
			BiHeight:   -ch, // top-down
			BiPlanes:   1,
			BiBitCount: 32,
		},
	}
	_, _, _ = setDIBitsToDevice.Call(memDC, 0, 0, uintptr(cw), uintptr(ch), 0, 0, 0, uintptr(ch),
		uintptr(unsafe.Pointer(&c.pix[0])), uintptr(unsafe.Pointer(&bmi)), 0)

	// Draw GGStore icon centered inside the header badge
	if w.hIcon != 0 {
		iconSize := w.sc(46)
		_, _, _ = drawIconEx.Call(memDC, uintptr(w.sc(28)+(w.sc(58)-iconSize)/2), uintptr(w.sc(24)+(w.sc(58)-iconSize)/2),
			w.hIcon, uintptr(iconSize), uintptr(iconSize), 0, 0, 3)
	}

	_, _, _ = setBkMode.Call(memDC, 1 /* TRANSPARENT */)
	title, sub := w.headerText()
	drawTextRect(memDC, title, w.rectLogical(102, 22, 430, 30), w.titleFont, rgb{0xF5, 0xF5, 0xF7}, 0x0820 /* DT_LEFT|DT_SINGLELINE|DT_NOPREFIX */)
	drawTextRect(memDC, sub, w.rectLogical(102, 54, 430, 48), w.subFont, rgb{0xA1, 0xA1, 0xAA}, 0x0810 /* DT_LEFT|DT_WORDBREAK|DT_NOPREFIX */)

	if w.page == 0 {
		drawTextRect(memDC, "Папка установки", w.rectLogical(48, 132, 300, 22), w.secFont, rgb{0xE5, 0xE5, 0xEA}, 0x0820)
		if rc, ok := w.buttonRect(hitBrowse); ok {
			drawTextRect(memDC, "Обзор…", rc, w.btnFont, rgb{0xF5, 0xF5, 0xF7}, 0x0825)
		}
		drawTextRect(memDC, "Создать ярлык на рабочем столе", w.rectLogical(78, 226, 434, 28), w.uiFont, rgb{0xF5, 0xF5, 0xF7}, 0x0824)
		if w.allowLaunch {
			drawTextRect(memDC, "Запустить GGStore после установки", w.rectLogical(78, 262, 434, 28), w.uiFont, rgb{0xF5, 0xF5, 0xF7}, 0x0824)
		}
		foot := "Установка выполняется в профиль текущего пользователя без прав администратора."
		if w.existing.Found {
			foot = "Ваши файлы сессии Apple Account, история устройств и кэш IPA не затрагиваются."
		}
		drawTextRect(memDC, foot, w.rectLogical(48, 302, 464, 20), w.hintFont, rgb{0x8E, 0x8E, 0x93}, 0x0820)

		if rc, ok := w.buttonRect(hitRemove); ok {
			drawTextRect(memDC, "Удалить", rc, w.btnFont, rgb{0xFF, 0x69, 0x61}, 0x0825)
		}
		if rc, ok := w.buttonRect(hitCancel); ok {
			drawTextRect(memDC, "Отмена", rc, w.uiFont, rgb{0xE5, 0xE5, 0xEA}, 0x0825)
		}
		if rc, ok := w.buttonRect(hitPrimary); ok {
			drawTextRect(memDC, w.primaryLabel(), rc, w.btnFont, colWhite, 0x0825)
		}
	} else if w.page == 1 {
		w.mu.Lock()
		pct := w.progress
		st := w.statusText
		w.mu.Unlock()
		drawTextRect(memDC, st, w.rectLogical(48, 182, 404, 26), w.secFont, rgb{0xF5, 0xF5, 0xF7}, 0x0820)
		drawTextRect(memDC, fmt.Sprintf("%d%%", pct), w.rectLogical(452, 182, 60, 26), w.secFont, colBlue, 0x0822 /* DT_RIGHT|DT_SINGLELINE|DT_NOPREFIX */)
		drawTextRect(memDC, "Не закрывайте окно до завершения проверки подлинности и копирования файлов.",
			w.rectLogical(48, 242, 464, 42), w.hintFont, rgb{0x8E, 0x8E, 0x93}, 0x0810)
	} else {
		var heading, body string
		if w.page == 2 {
			if w.isUninstall {
				heading = "Удаление завершено"
				body = "GGStore, запись в списке программ Windows и ярлыки удалены."
			} else {
				heading = "Готово к запуску"
				body = fmt.Sprintf("Папка установки:\n%s", filepath.Dir(w.installedExe))
			}
		} else {
			w.mu.Lock()
			errMsg := w.statusText
			w.mu.Unlock()
			heading = "Ошибка операции"
			body = errMsg
		}
		drawTextRect(memDC, heading, w.rectLogical(48, 200, 464, 28), w.doneFont, rgb{0xF5, 0xF5, 0xF7}, 0x0821 /* DT_CENTER|DT_SINGLELINE|DT_NOPREFIX */)
		drawTextRect(memDC, body, w.rectLogical(52, 232, 456, 86), w.subFont, rgb{0xA1, 0xA1, 0xAA}, 0x0811 /* DT_CENTER|DT_WORDBREAK|DT_NOPREFIX */)
		if rc, ok := w.buttonRect(hitPrimary); ok {
			drawTextRect(memDC, w.primaryLabel(), rc, w.btnFont, colWhite, 0x0825)
		}
	}

	_, _, _ = bitBlt.Call(hdc, 0, 0, uintptr(cw), uintptr(ch), memDC, 0, 0, srcCopy)
}

func (w *wizardState) paintCheckbox(c *canvas, id hitID, checked bool) {
	rc, ok := w.buttonRect(id)
	if !ok {
		return
	}
	sz := w.sc(18)
	bx := rc.Left
	by := rc.Top + (rc.Bottom-rc.Top-sz)/2
	if checked {
		fill := colBlue
		if w.hover == id {
			fill = colBlueHover
		}
		c.drawRoundedBox(bx, by, bx+sz, by+sz, w.sc(5), fill, fill, w.scF(1))
		// Crisp white checkmark vector inside box
		fx, fy := float64(bx), float64(by)
		fsz := float64(sz)
		c.drawSegment(fx+fsz*0.24, fy+fsz*0.52, fx+fsz*0.43, fy+fsz*0.72, w.scF(2.1), colWhite)
		c.drawSegment(fx+fsz*0.43, fy+fsz*0.72, fx+fsz*0.78, fy+fsz*0.30, w.scF(2.1), colWhite)
	} else {
		border := rgb{0x4E, 0x4E, 0x58}
		if w.hover == id {
			border = rgb{0x72, 0x72, 0x80}
		}
		c.drawRoundedBox(bx, by, bx+sz, by+sz, w.sc(5), colWell, border, w.scF(1.2))
	}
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
	w.launchAfter = w.allowLaunch && w.chkLaunch
	w.isUninstall = false
	w.page = 1
	w.progress = 5
	w.statusText = "Подготовка установки…"
	w.layoutEdit()
	_, _, _ = invalidateRect.Call(w.hwnd, 0, 0)

	go func() {
		installedExe, err := performInstall(installOptions{
			TargetDir:     targetDir,
			LegacyDir:     w.existing.LegacyInstallDir,
			CreateDesktop: w.chkDesk,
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
	w.layoutEdit()
	_, _, _ = invalidateRect.Call(w.hwnd, 0, 0)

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

func (w *wizardState) triggerAction(id hitID) {
	switch id {
	case hitInput:
		_, _, _ = setFocus.Call(w.ctlEdit)
	case hitBrowse:
		if w.page == 0 {
			w.browseFolder()
		}
	case hitChkDesk:
		if w.page == 0 {
			w.chkDesk = !w.chkDesk
			_, _, _ = invalidateRect.Call(w.hwnd, 0, 0)
		}
	case hitChkLaunch:
		if w.page == 0 && w.allowLaunch {
			w.chkLaunch = !w.chkLaunch
			_, _, _ = invalidateRect.Call(w.hwnd, 0, 0)
		}
	case hitRemove:
		if w.page == 0 && w.existing.Found {
			w.startUninstall()
		}
	case hitCancel:
		if w.page == 0 {
			_, _, _ = destroyWindow.Call(w.hwnd)
		}
	case hitPrimary:
		if w.page == 0 {
			w.startInstall()
		} else if w.page >= 2 {
			if w.page == 2 && !w.isUninstall && w.allowLaunch && w.installedExe != "" {
				_ = launchInstalledApp(w.installedExe)
			}
			_, _, _ = destroyWindow.Call(w.hwnd)
		}
	}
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

		w.initFonts()
		w.brushEdit, _, _ = createSolidBrush.Call(0x002C2626) // BGR of #26262C

		inst, _, _ := getModuleHandleW.Call(0)
		iconSize := w.sc(64)
		w.hIcon, _, _ = loadImageW.Call(inst, 1, 1 /* IMAGE_ICON */, uintptr(iconSize), uintptr(iconSize), 0)

		clsEdit, _ := syscall.UTF16PtrFromString("EDIT")
		txtEdit, _ := syscall.UTF16PtrFromString(w.existing.InstallDir)
		w.ctlEdit, _, _ = createWindowExW.Call(0, uintptr(unsafe.Pointer(clsEdit)), uintptr(unsafe.Pointer(txtEdit)),
			uintptr(wsChild|wsVisible|wsTabStop|esAutoHScroll), 0, 0, 100, 20, hwnd, idEditDir, inst, 0)

		w.syncWindowDPI(true)
		w.layoutEdit()
		return 0

	case wmDpiChanged:
		newDpi := int32(wParam & 0xFFFF)
		if newDpi > 0 {
			w.dpi = newDpi
			w.initFonts()
			inst, _, _ := getModuleHandleW.Call(0)
			iconSize := w.sc(64)
			w.hIcon, _, _ = loadImageW.Call(inst, 1, 1, uintptr(iconSize), uintptr(iconSize), 0)
			w.syncWindowDPI(false)
			w.layoutEdit()
			_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		}
		return 0

	case wmEraseBkgnd:
		return 1

	case wmPaint:
		w.render()
		return 0

	case wmCtlEdit:
		_, _, _ = setBkMode.Call(wParam, 2 /* OPAQUE */)
		_, _, _ = setBkColor.Call(wParam, 0x002C2626) // BGR of #26262C
		_, _, _ = setTextColor.Call(wParam, 0x00F7F5F5) // BGR of #F5F5F7
		return w.brushEdit

	case wmCommand:
		id := uint16(wParam & 0xFFFF)
		code := uint16((wParam >> 16) & 0xFFFF)
		if id == idEditDir && (code == enSetFocus || code == enKillFocus) {
			w.editFocused = code == enSetFocus
			_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		}
		return 0

	case wmMouseMove:
		if !w.tracking {
			tme := trackMouseEvt{CbSize: uint32(unsafe.Sizeof(trackMouseEvt{})), DwFlags: 0x02 /* TME_LEAVE */, HwndTrack: hwnd}
			_, _, _ = trackMouseEvent.Call(uintptr(unsafe.Pointer(&tme)))
			w.tracking = true
		}
		mx := int32(int16(lParam & 0xFFFF))
		my := int32(int16((lParam >> 16) & 0xFFFF))
		h := w.hitTest(mx, my)
		if h != w.hover {
			w.hover = h
			_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		}
		return 0

	case wmMouseLeave:
		w.tracking = false
		if w.hover != hitNone {
			w.hover = hitNone
			_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		}
		return 0

	case wmSetCursor:
		if (lParam & 0xFFFF) == 1 /* HTCLIENT */ {
			switch w.hover {
			case hitBrowse, hitChkDesk, hitChkLaunch, hitRemove, hitCancel, hitPrimary:
				hand, _, _ := loadCursorW.Call(0, 32649 /* IDC_HAND */)
				_, _, _ = setCursor.Call(hand)
				return 1
			case hitInput:
				ibeam, _, _ := loadCursorW.Call(0, 32513 /* IDC_IBEAM */)
				_, _, _ = setCursor.Call(ibeam)
				return 1
			}
		}

	case wmLButtonDown:
		mx := int32(int16(lParam & 0xFFFF))
		my := int32(int16((lParam >> 16) & 0xFFFF))
		h := w.hitTest(mx, my)
		w.pressed = h
		w.hover = h
		if h != hitNone {
			_, _, _ = setCapture.Call(hwnd)
			_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		}
		return 0

	case wmLButtonUp:
		if w.pressed != hitNone {
			_, _, _ = releaseCapture.Call()
		}
		mx := int32(int16(lParam & 0xFFFF))
		my := int32(int16((lParam >> 16) & 0xFFFF))
		h := w.hitTest(mx, my)
		wasPressed := w.pressed
		w.pressed = hitNone
		w.hover = h
		_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		if wasPressed != hitNone && h == wasPressed {
			w.triggerAction(h)
		}
		return 0

	case wmAppProgress:
		_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		return 0

	case wmAppDone:
		if wParam == 1 {
			w.page = 2
			w.progress = 100
		} else {
			w.page = 3
		}
		w.layoutEdit()
		_, _, _ = invalidateRect.Call(hwnd, 0, 0)
		return 0

	case wmClose:
		if w.page == 1 {
			return 0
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

	if setProcessDpiCtx.Find() == nil {
		_, _, _ = setProcessDpiCtx.Call(^uintptr(3)) // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 (-4)
	}

	existing := detectExistingInstall()
	if targetOverride != "" {
		existing.InstallDir = targetOverride
	}
	activeWiz = &wizardState{
		dpi:         96,
		existing:    existing,
		allowLaunch: allowLaunch,
		skipSystem:  skipSystem,
		chkDesk:     true,
		chkLaunch:   true,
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

	title, _ := syscall.UTF16PtrFromString("Установка GGStore")
	style := uintptr(wsOverlapped | wsCaption | wsSysMenu | wsMinimizeBox)
	hwnd, _, err := createWindowExW.Call(wsExControlPrnt, uintptr(unsafe.Pointer(clsName)),
		uintptr(unsafe.Pointer(title)), style, 100, 100, logicalClientW, logicalClientH,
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
		if m.Message == wmKeyDown {
			if m.WParam == vkReturn {
				if activeWiz.page == 0 || activeWiz.page >= 2 {
					activeWiz.triggerAction(hitPrimary)
					continue
				}
			} else if m.WParam == vkEscape {
				if activeWiz.page == 0 {
					activeWiz.triggerAction(hitCancel)
					continue
				} else if activeWiz.page >= 2 {
					activeWiz.triggerAction(hitPrimary)
					continue
				}
			}
		}
		focused, _, _ := getFocus.Call()
		_ = focused
		_, _, _ = translateMessage.Call(uintptr(unsafe.Pointer(&m)))
		_, _, _ = dispatchMessageW.Call(uintptr(unsafe.Pointer(&m)))
	}
	return nil
}
