# Ревью нативных зависимостей и подписи Windows — GGStore 1.0.0

> [!NOTE]
> Это **внутреннее техническое ревью** исходного кода и скомпилированных бинарников,
> выполненное в рамках проекта, а **не** независимый сторонний аудит безопасности
> и не сертификация.

## 1. Статус подписи Windows Authenticode

- **Текущий статус бинарных файлов:** `GGStore.exe`, `gg-ipa-engine.exe` и
  `GGStore-Setup.exe` пока **не подписаны доверенным внешним сертификатом
  Authenticode** (`NotSigned`). Локально сгенерированный самоподписанный сертификат
  не устраняет предупреждение Windows SmartScreen на компьютерах пользователей.
- **Что подготовлено для подписи:**
  1. Загрузка и SHA-512/SHA-256 верификация официального `signtool.exe`
     (`Microsoft.Windows.SDK.BuildTools 10.0.28000.2957` с `api.nuget.org`) через
     [tools/acquire_windows_sdk.py](tools/acquire_windows_sdk.py), закреплённого в
     [upstream/windows-sdk-buildtools.json](upstream/windows-sdk-buildtools.json).
  2. Скрипт [tools/sign_authenticode.py](tools/sign_authenticode.py) для подписи
     `vendor/bin/gg-ipa-engine.exe`, `dist/GGStore/GGStore.exe` и
     `dist/GGStore-Setup.exe` алгоритмом SHA-256 с меткой времени RFC 3161 и
     последующей проверкой `signtool.exe verify /pa`.
  3. Воспроизводимый GitHub Actions workflow
     [.github/workflows/release-build.yml](.github/workflows/release-build.yml)
     для интеграции с бесплатной программой подписи open-source проектов
     **SignPath.io** (или подписи через `--pfx` / аппаратный/облачный токен
     `--thumbprint`, например Certum SimplySign).

### Как подписать релиз при наличии сертификата

```powershell
# Вариант A: PFX-файл (пароль запрашивается интерактивно или через $env:GG_SIGN_PFX_PASSWORD)
.\.build-venv\Scripts\python.exe tools/sign_authenticode.py --pfx C:\path\to\codesign.pfx

# Вариант B: установленный сертификат / облачный токен (Certum SimplySign и т. п.) по SHA-1 отпечатку
.\.build-venv\Scripts\python.exe tools/sign_authenticode.py --thumbprint <40_HEX_SHA1>

# Вариант C: проверка подписи
.\.build-venv\Scripts\python.exe tools/sign_authenticode.py --verify-only
```

---

## 2. Сокращение поверхности нативных и транзитивных зависимостей

При переходе с `0.16` на `0.17` из сборки [tools/build.py](tools/build.py)
исключены неиспользуемые транзитивные пакеты, которые подтягивались CLI-частью
`pymobiledevice3` (`PIL`, `IPython`, `jedi`, `parso`, `setuptools`, `pkg_resources`,
`av`, `fastapi`, `uvicorn`, `starlette`, `typer`, `matplotlib`, `tkinter`):

| Метрика | Сборка 0.16 | Сборка GGStore 1.0.0 |
|---|---|---|
| Нативных PE-файлов в `dist/GGStore` (`.exe`/`.dll`/`.pyd`) | 123 (122 в `_internal` + `GG-IPA.exe`) | 113 (112 в `_internal` + `GGStore.exe`) |
| Объём нативных PE-файлов в `dist/GGStore` | ~143,7 МБ | 144 892 812 байт (~138,2 МиБ) |
| Исключённые каталоги данных/кода | — | `PIL` (~12,9 МБ), `jedi` (~12,4 МБ), `IPython`, `parso`, `setuptools` |

---

## 3. Проверка PE-флагов и загрузчиков (`upstream/native-binary-audit-100.json`)

Скрипт [tools/audit_native_binaries.py](tools/audit_native_binaries.py) проверил все
**115** нативных PE-файлов (`dist/GGStore`, `GGStore-Setup.exe`, а также
`libunicorn.dll` из изолированного профиля):

- **ASLR (`DYNAMIC_BASE`), `HIGH_ENTROPY_VA` и DEP (`NX_COMPAT`):**
  присутствуют у **113 из 115** проверенных PE-файлов, включая `GGStore.exe`,
  `gg-ipa-engine.exe`, `GGStore-Setup.exe`, Qt6/PySide6, CPython 3.14,
  `cryptography`, `libunicorn.dll` и `OpenConsole.exe`.
  - Единственные 2 исключения — legacy-компоненты `winpty/winpty.dll` и
    `winpty/winpty-agent.exe` из состава `pywinpty`.
  - **Снижение риска в 0.17:** [ggapp/terminal.py](ggapp/terminal.py) теперь
    принудительно передаёт `backend=Backend.ConPTY` в `PtyProcess.spawn`, чтобы на
    Windows 10/11 использовался встроенный ConPTY + подписанный `OpenConsole.exe`,
    а не legacy-агент `winpty`.
- **Control Flow Guard (CFG):** включён у системных/Qt/MSVC-библиотек;
  отсутствует у 77 расширений `.pyd`/MinGW/Go (в т. ч. CPython `.pyd`,
  `chardet`, `libunicorn.dll` и Go-бинарников, где Go не использует MSVC CFG).
- **Цифровые подписи сторонних DLL в комплекте:** присутствуют в таблице
  безопасности у 68 из 115 файлов (CPython, Qt6/PySide6, `MSVCP140`/`VCRUNTIME140`,
  `OpenConsole.exe`); отсутствуют у Go-бинарников, PyInstaller bootloader,
  `chardet`/`_cffi_backend`/`libunicorn.dll`.

---

## 4. Аудит загрузки и памяти нативного движка Unicorn (`backend/ipatool/internal/sap/unicorn`)

Проверены активные Go-файлы загрузки и адаптации `libunicorn.dll` под Windows:

1. **Загрузка и кэширование (`cache.go`, `cache_runtime.go`, `artifact_http.go`, `library_windows.go`):**
   - Скачивание артефакта Unicorn разрешено только по HTTPS (порт 443, без userinfo,
     ≤ 3 перенаправлений) со строгого списка хостов (`github.com` по точному пути
     релиза `2.1.4`, `release-assets.githubusercontent.com`,
     `objects.githubusercontent.com`, `files.pythonhosted.org`, `mirror.msys2.org`).
   - Размер скачивания и распаковки ограничен 64 МиБ; проверяются SHA-256 архива и
     SHA-256 распакованного `libunicorn.dll`.
   - В 0.17 в `fileMatchesSHA256` добавлена проверка `os.Lstat` + `Mode().IsRegular()`,
     отклоняющая симлинки и каталоги по пути кэшированного `libunicorn.dll`.
   - `LoadLibraryEx` вызывается с флагами
     `LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32`, исключающими
     поиск DLL в текущем рабочем каталоге (защита от DLL hijacking).
2. **Патчинг IAT и работа с памятью (`library_prepare_windows.go`, `library_prepare_windows_amd64.go`):**
   - Парсинг заголовков PE32+ ограничен реальным диапазоном загруженного модуля
     (`GetModuleInformation`) и проверяет все смещения и длины.
   - Чтение и запись памяти модуля выполняются через `ReadProcessMemory` /
     `WriteProcessMemory` без приведения произвольных `uintptr` к указателям Go.
   - `VirtualProtect` восстанавливает исходную защиту страницы сразу после замены
     записи IAT; шаблон `amd64Longjmp` выделяется как `PAGE_READWRITE`,
     заполняется, переводится в `PAGE_EXECUTE_READ` (без постоянных RWX-страниц) и
     очищается через `FlushInstructionCache`.
   - `go vet -tags ggengine` по всем 8 активным пакетам (включая `internal/sap/unicorn`)
     выдаёт **0 диагностик**; модульные тесты `library_memory_windows_test.go`
     проходят.

---

## 5. Известные уязвимости (OSV) и ограничения

- Повторный запрос `tools/check_advisories.py` по всем **142** зависимостям Python и Go
  вернул **0 известных совпадений** ([upstream/engine-advisory-report.json](upstream/engine-advisory-report.json)).
- Отсутствие записей в OSV не доказывает отсутствие неизвестных уязвимостей (0-day)
  в нативном коде Qt, CPython, OpenSSL (`cryptography`) или `libunicorn.dll`.
- Для публичного распространения без предупреждений SmartScreen по-прежнему нужна
  подпись `gg-ipa-engine.exe`, `GGStore.exe` и `GGStore-Setup.exe` доверенным
  внешним сертификатом Authenticode.
