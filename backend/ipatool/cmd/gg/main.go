//go:build windows

// GG IPA's narrow Windows backend: no MCP server, paid purchases, plaintext
// session files, password flags, verbose dumps or automatic credential refresh.
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/majd/ipatool/v2/internal/ggsecurity"
	"github.com/majd/ipatool/v2/internal/sap/assets"
	"github.com/majd/ipatool/v2/internal/sap/unicorn"
	"github.com/majd/ipatool/v2/internal/storeauth"
	"github.com/majd/ipatool/v2/pkg/appstore"
	"github.com/majd/ipatool/v2/pkg/util/machine"
	"github.com/majd/ipatool/v2/pkg/util/operatingsystem"
	"github.com/schollz/progressbar/v3"
	"golang.org/x/term"
)

var version = "0.6.0-dev"
var outputMu sync.Mutex

func emit(value any) {
	outputMu.Lock()
	defer outputMu.Unlock()
	_ = json.NewEncoder(os.Stdout).Encode(value)
}
func stage(name string) { emit(map[string]any{"stage": name}) }

func main() {
	if err := run(os.Args[1:]); err != nil {
		code, message := publicError(err)
		emit(map[string]any{"success": false, "code": code, "error": message})
		os.Exit(1)
	}
}

func readSecret(prompt string, masked bool) (string, error) {
	if _, err := fmt.Fprint(os.Stderr, prompt); err != nil {
		return "", err
	}
	if masked {
		value, err := term.ReadPassword(int(os.Stdin.Fd()))
		fmt.Fprintln(os.Stderr)
		defer clear(value)
		if err != nil {
			return "", err
		}
		return string(value), nil
	}
	line, err := bufio.NewReader(os.Stdin).ReadString('\n')
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(line), nil
}

func run(args []string) error {
	if len(args) == 1 && args[0] == "--version" {
		fmt.Println("GG IPA Engine version " + version)
		return nil
	}
	if len(args) >= 2 && args[0] == "--format" && args[1] == "json" {
		args = args[2:]
	}
	scope := ""
	if len(args) >= 1 && args[0] == "--account-scope" {
		if len(args) < 3 {
			return errArguments
		}
		scope, args = args[1], args[2:]
		if err := validateAccountScope(scope); err != nil {
			return err
		}
	}
	if len(args) == 0 {
		return errArguments
	}
	if scope != "" && (args[0] == "auth" || args[0] == "prepare") {
		return errArguments
	}
	unlock, err := acquireEngineLock()
	if err != nil {
		return err
	}
	defer unlock()
	if args[0] == "prepare" {
		if len(args) != 1 {
			return errArguments
		}
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
		defer cancel()
		stage("apple_components")
		ctx = assets.WithProgress(ctx, func(p assets.Progress) {
			emit(map[string]any{"stage": "apple_components", "bytes": p.Bytes, "requests": p.Requests})
		})
		if _, err := assets.Load(ctx); err != nil {
			return fmt.Errorf("%w: %w", errPrepareAssets, err)
		}
		stage("native_runtime")
		if err := unicorn.Prepare(ctx); err != nil {
			return fmt.Errorf("%w: %w", errPrepareRuntime, err)
		}
		emit(map[string]any{"success": true, "stage": "components_ready"})
		return nil
	}
	assets.SetCacheOnly(true)
	unicorn.SetCacheOnly(true)
	root, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	directory := filepath.Join(root, "GG IPA", "Session")
	if args[0] == "auth" && len(args) == 2 && args[1] == "revoke" {
		if err := ggsecurity.ClearAuthSession(directory); err != nil {
			return err
		}
		emit(map[string]any{"success": true})
		return nil
	}
	storage, err := ggsecurity.Open(directory)
	if err != nil {
		return err
	}
	jar, err := ggsecurity.NewCookies(storage)
	if err != nil {
		return err
	}
	system := operatingsystem.New()
	store := appstore.NewAppStore(appstore.Args{Keychain: storage, CookieJar: jar, OperatingSystem: system, Machine: machine.New(machine.Args{OS: system})})
	if args[0] == "auth" {
		if len(args) != 2 {
			return errArguments
		}
		switch args[1] {
		case "login":
			// Complete credential-free preparation before asking for any secret.
			stage("verify_components")
			ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			defer cancel()
			if _, err := assets.Load(ctx); err != nil {
				return errComponents
			}
			if err := unicorn.Prepare(ctx); err != nil {
				return errComponents
			}
			email, err := readSecret("enter Apple ID (email address or phone number): ", false)
			if err != nil {
				return err
			}
			password, err := readSecret("enter password: ", true)
			if err != nil {
				return err
			}
			defer func() { password = "" }()
			if email == "" || password == "" {
				return errArguments
			}
			stage("apple_sign_in")
			result, err := loginWithDelivery(store, storage, jar, email, password)
			password = ""
			if err != nil {
				return err
			}
			if err = jar.Save(); err != nil {
				return err
			}
			emit(map[string]any{"success": true, "email": result.Account.Email, "name": result.Account.Name})
			return nil
		case "info":
			info, err := store.AccountInfo()
			if err != nil {
				return errSession
			}
			emit(map[string]any{"success": true, "email": info.Account.Email, "name": info.Account.Name})
			return nil
		default:
			return errArguments
		}
	}
	info, err := store.AccountInfo()
	if err != nil {
		return errSession
	}
	if scope != "" && !matchesAccountScope(scope, info.Account.Email) {
		return errAccountChanged
	}
	flags := flag.NewFlagSet(args[0], flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	platformValue := flags.String("platform", "iphone", "")
	switch args[0] {
	case "resolve-owned", "acquire-free":
		id := flags.Int64("app-id", 0, "")
		confirmFree := flags.Bool("confirm-free", false, "")
		expectedBundle := flags.String("expected-bundle", "", "")
		if err := flags.Parse(args[1:]); err != nil || flags.NArg() != 0 || *id <= 0 {
			return errArguments
		}
		ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
		defer cancel()
		if args[0] == "acquire-free" {
			if !*confirmFree || *expectedBundle == "" || len(*expectedBundle) > 255 {
				return errArguments
			}
			if _, err := store.AcquireFree(appstore.LookupInput{Account: info.Account, AppID: *id, BundleID: *expectedBundle, Platform: appstore.PlatformIPhone}); err != nil {
				return err
			}
		}
		app, err := store.ResolveOwnedApp(ctx, info.Account, *id)
		if err != nil {
			return err
		}
		key := "recovered-apps-v1:" + info.Account.DirectoryServicesID
		var saved []appstore.App
		if data, e := storage.Get(key); e == nil {
			_ = json.Unmarshal(data, &saved)
		}
		found := false
		for i := range saved {
			if saved[i].ID == app.ID {
				saved[i] = app
				found = true
			}
		}
		if !found {
			saved = append(saved, app)
		}
		data, err := json.Marshal(saved)
		if err != nil {
			return err
		}
		if err = storage.Set(key, data); err != nil {
			return err
		}
		emit(map[string]any{"success": true, "apps": apps([]appstore.App{app})})
		return nil
	case "search":
		if len(args) < 2 {
			return errArguments
		}
		query := args[1]
		limit := flags.Int64("limit", 20, "")
		if err := flags.Parse(args[2:]); err != nil || flags.NArg() != 0 || *limit < 1 || *limit > 100 || len(query) > 256 {
			return errArguments
		}
		platform, err := parsePlatform(*platformValue)
		if err != nil {
			return err
		}
		result, err := store.Search(appstore.SearchInput{Account: info.Account, Term: query, Limit: *limit, Platform: platform})
		if err != nil {
			return err
		}
		emit(map[string]any{"success": true, "apps": apps(result.Results), "count": result.Count})
		return nil
	case "list-purchases":
		all := flags.Bool("all", false, "")
		page := flags.Int("page", 1, "")
		limit := flags.Int("max-results", 20, "")
		if err := flags.Parse(args[1:]); err != nil || flags.NArg() != 0 || *page < 1 || *limit < 1 || *limit > 100 {
			return errArguments
		}
		var platform appstore.Platform
		var err error
		if *platformValue != "all" {
			platform, err = parsePlatform(*platformValue)
		}
		if err != nil {
			return err
		}
		result, err := store.OwnedApps(appstore.OwnedAppsInput{Account: info.Account, Page: *page, Limit: *limit, Platform: platform, All: *all})
		if err != nil {
			return err
		}
		if *all && (platform == "" || platform == appstore.PlatformIPhone) {
			var saved []appstore.App
			if data, e := storage.Get("recovered-apps-v1:" + info.Account.DirectoryServicesID); e == nil && json.Unmarshal(data, &saved) == nil {
				seen := map[int64]bool{}
				for _, app := range result.Results {
					seen[app.ID] = true
				}
				for _, app := range saved {
					if !seen[app.ID] {
						result.Results = append(result.Results, app)
						seen[app.ID] = true
					}
				}
				result.Count = len(result.Results)
				result.TotalCount = result.Count
			}
		}
		emit(map[string]any{"success": true, "apps": apps(result.Results), "count": result.Count, "totalCount": result.TotalCount, "page": result.Page, "country": result.CountryCode})
		return nil
	case "download":
		id := flags.Int64("app-id", 0, "")
		destination := flags.String("output", "", "")
		if err := flags.Parse(args[1:]); err != nil || flags.NArg() != 0 || *id <= 0 || *destination == "" || !filepath.IsAbs(*destination) || strings.ToLower(filepath.Ext(*destination)) != ".ipa" {
			return errArguments
		}
		if _, err := os.Lstat(*destination); !os.IsNotExist(err) {
			return errDestination
		}
		platform, err := parsePlatform(*platformValue)
		if err != nil {
			return err
		}
		ctx, cancel := context.WithTimeout(context.Background(), 30*time.Minute)
		defer cancel()
		stage("download")
		bar := progressbar.NewOptions64(-1, progressbar.OptionSetWriter(io.Discard))
		stopProgress := reportDownloadProgress(ctx, bar)
		result, err := store.Download(appstore.DownloadInput{Context: ctx, Account: info.Account, App: appstore.App{ID: *id}, OutputPath: *destination, Platform: platform, Progress: bar})
		stopProgress()
		if err != nil {
			return err
		}
		if err := store.ReplicateSinf(appstore.ReplicateSinfInput{Sinfs: result.Sinfs, PackagePath: result.DestinationPath}); err != nil {
			return err
		}
		emit(map[string]any{"success": true, "output": result.DestinationPath})
		return nil
	default:
		return errArguments
	}
}

func parsePlatform(s string) (appstore.Platform, error) {
	if s != "iphone" && s != "ipad" {
		return "", errArguments
	}
	return appstore.ParsePlatform(s)
}
func apps(input []appstore.App) []map[string]any {
	result := make([]map[string]any, 0, len(input))
	for _, app := range input {
		result = append(result, map[string]any{"id": app.ID, "name": app.Name, "bundleID": app.BundleID, "version": app.Version, "price": app.Price, "priceKnown": app.PriceKnown, "seller": app.Seller, "currency": app.Currency, "artwork": app.ArtworkURL, "platforms": app.Platforms})
	}
	return result
}

var (
	errArguments      = errors.New("invalid arguments")
	errSession        = errors.New("session expired or missing")
	errComponents     = errors.New("components must be prepared")
	errDestination    = errors.New("destination exists or unavailable")
	errPrepareAssets  = errors.New("failed to prepare apple assets")
	errPrepareRuntime = errors.New("failed to prepare native runtime")
)

func publicError(err error) (string, string) {
	switch {
	case errors.Is(err, errEngineBusy):
		return "operation_busy", "Другая копия GG IPA выполняет операцию. Дождитесь её завершения и повторите действие."
	case errors.Is(err, errAccountChanged):
		return "account_changed", "Аккаунт изменился в другой копии программы. Обновите список или войдите заново."
	case errors.Is(err, appstore.ErrFreeOnly):
		return "free_only", "Цена или приложение изменились. Получение остановлено: доступны только подтверждённо бесплатные приложения."
	case errors.Is(err, appstore.ErrAcquireNeedsStore):
		return "acquire_in_store", "Apple требует завершить получение в App Store: например, подтвердить условия, возраст или настройки аккаунта. Автоматический повтор не выполнялся."
	case errors.Is(err, storeauth.ErrGSACredentials):
		return "apple_credentials_rejected", "Apple отклонила Apple ID, пароль или подготовку сессии. Проверьте логин и пароль; повторные попытки автоматически не выполняются."
	case errors.Is(err, storeauth.ErrGSACode):
		return "verification_code_rejected", "Apple не приняла этот код подтверждения."
	case errors.Is(err, storeauth.ErrGSAProtocol):
		return "verification_protocol_error", "Apple вернула неподдерживаемый ответ проверки. Отправка кода не подтверждена."
	case errors.Is(err, storeauth.ErrGSAUnsupported):
		return "verification_method_unavailable", "Apple не предоставила доступный способ подтверждения для этой сессии."
	case errors.Is(err, storeauth.ErrGSARateLimit):
		return "verification_rate_limited", "Достигнут предел запросов подтверждения. Подождите перед новой попыткой входа."
	case errors.Is(err, errAppleAccountLocked), errors.Is(err, storeauth.ErrGSAAccountLocked):
		return "apple_account_locked", "Apple временно заблокировала или ограничила вход в этот Apple Account из соображений безопасности. Не повторяйте попытки входа; разблокируйте аккаунт на iforgot.apple.com или в Настройках iPhone."
	case errors.Is(err, errStoreAfterVerification):
		return "store_verification_unavailable", "Сессия подтверждения Apple не дала подходящего запроса 2FA для App Store. Вход не завершён."
	case errors.Is(err, errVerificationCancelled):
		return "cancelled", "Вход отменён."
	case errors.Is(err, errArguments):
		return "invalid_arguments", "Недопустимые параметры запроса."
	case errors.Is(err, errSession), errors.Is(err, appstore.ErrPasswordTokenExpired):
		return "sign_in_required", "Сессия истекла или отсутствует. Войдите заново."
	case errors.Is(err, errComponents):
		return "prepare_required", "Сначала подготовьте компоненты Apple без ввода пароля."
	case errors.Is(err, errDestination):
		return "destination_unavailable", "Файл назначения уже существует или недоступен."
	case errors.Is(err, appstore.ErrLicenseRequired):
		return "license_required", "У аккаунта нет доступной лицензии на это приложение."
	case errors.Is(err, appstore.ErrRedownloadUnavailable):
		return "redownload_unavailable", "Apple сейчас не выдаёт это приложение для повторной загрузки. Установка недоступна."
	case errors.Is(err, context.DeadlineExceeded):
		return "timeout", "Превышено время ожидания. Операция остановлена."
	case errors.Is(err, errPrepareAssets):
		return "prepare_assets_failed", "Не удалось загрузить системные компоненты Apple. Проверьте подключение к интернету (или VPN) и повторите попытку."
	case errors.Is(err, errPrepareRuntime):
		return "prepare_runtime_failed", "Не удалось подготовить локальный модуль запуска (Unicorn). Проверьте интернет и настройки антивируса, затем повторите попытку."
	}
	var network net.Error
	var verificationHTTP *storeauth.GSAHTTPError
	if errors.As(err, &verificationHTTP) {
		return "verification_http_error", fmt.Sprintf("Apple отклонила запрос подтверждения (HTTP %d). Отправка кода не подтверждена. Повторные запросы автоматически не выполняются.", verificationHTTP.Status)
	}
	if errors.As(err, &network) {
		return "network_error", "Сетевой запрос не завершён. Проверьте соединение и повторите операцию."
	}
	// Do not leak raw response bodies, signed URLs, cookie/token headers or
	// filenames from arbitrary upstream errors into logs or error dialogs.
	return "operation_failed", "Операция не выполнена. Данные ответа скрыты для защиты аккаунта. Проверьте доступность компонентов, сеть и состояние аккаунта."
}
