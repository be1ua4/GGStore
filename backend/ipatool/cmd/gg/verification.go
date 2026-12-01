//go:build windows

package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/majd/ipatool/v2/internal/ggsecurity"
	"github.com/majd/ipatool/v2/internal/storeauth"
	"github.com/majd/ipatool/v2/pkg/appstore"
)

var errStoreAfterVerification = errors.New("App Store did not accept verification")
var errVerificationCancelled = errors.New("verification cancelled")
var errAppleAccountLocked = errors.New("Apple Account temporarily locked or disabled")

func isAccountLockError(err error) bool {
	if err == nil {
		return false
	}
	msg := strings.ToLower(err.Error())
	for _, token := range []string{"locked", "disabled", "iforgot.apple.com", "security reasons", "заблокир", "отключ"} {
		if strings.Contains(msg, token) {
			return true
		}
	}
	return false
}

type loginStore interface {
	Login(appstore.LoginInput) (appstore.LoginOutput, error)
}
type verificationDelivery interface {
	Delivery() (string, int64, bool)
	Cooldown() int
	SendDevice(context.Context) error
	Phones(context.Context) ([]storeauth.GSAPhone, error)
	SendSMS(context.Context, int64) error
}

func isInvalidCredentialsError(err error) bool {
	if err == nil || errors.Is(err, appstore.ErrAuthCodeRequired) || isAccountLockError(err) {
		return false
	}
	msg := strings.ToLower(err.Error())
	for _, token := range []string{"incorrect", "invalid credentials", "apple id or password", "неверн"} {
		if strings.Contains(msg, token) {
			return true
		}
	}
	return false
}

// Store codes are submitted to Store directly; a GrandSlam code is not first
// consumed by another verification endpoint. Acceptance must be established by
// an actual Store account/token response, not by the code-send response.
func loginWithDelivery(store loginStore, storage *ggsecurity.Store, jar http.CookieJar, email, password string) (appstore.LoginOutput, error) {
	result, err := store.Login(appstore.LoginInput{Email: email, Password: password})
	if err != nil {
		if isAccountLockError(err) {
			return result, errAppleAccountLocked
		}
		if isInvalidCredentialsError(err) {
			return result, storeauth.ErrGSACredentials
		}
	}
	if !errors.Is(err, appstore.ErrAuthCodeRequired) {
		return result, err
	}
	stage("verification_session")
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
	defer cancel()
	client := storeauth.NewHTTPClient(jar)
	var ephemeral []byte
	usedSavedGSA := false
	defer func() { clear(ephemeral) }()
	provider := func(ctx context.Context) (http.Header, error) {
		var headers http.Header
		var next []byte
		var e error
		if len(ephemeral) == 0 {
			if savedGSA, getErr := storage.Get("gsa-anisette-v1"); getErr == nil && len(savedGSA) > 0 {
				headers, next, e = storeauth.FreshGSAHeaders(ctx, savedGSA)
				clear(savedGSA)
				if e == nil {
					usedSavedGSA = true
				}
			} else {
				e = storeauth.ErrGSAProtocol
			}
			if e != nil {
				usedSavedGSA = false
				seed, _ := storage.Get("anisette-v4")
				defer clear(seed)
				headers, next, e = storeauth.AnisetteHeaders(ctx, client, seed)
			}
		} else {
			headers, next, e = storeauth.FreshGSAHeaders(ctx, ephemeral)
		}
		if e != nil {
			return nil, e
		}
		if storage != nil && len(next) > 0 {
			_ = storage.Set("gsa-anisette-v1", next)
		}
		clear(ephemeral)
		ephemeral = next
		return headers, nil
	}
	// Provisioning may add Apple's validated root to this isolated client.
	// Clone its transport only after provisioning, and use that first OTP once.
	firstHeaders, err := provider(ctx)
	if err != nil {
		return result, err
	}
	gsa := storeauth.NewGSA(client, func(ctx context.Context) (http.Header, error) {
		if firstHeaders != nil {
			h := firstHeaders
			firstHeaders = nil
			return h, nil
		}
		return provider(ctx)
	})
	defer gsa.Close()
	if err = gsa.Begin(ctx, email, password); err != nil {
		if errors.Is(err, storeauth.ErrGSAAccountLocked) || isAccountLockError(err) {
			return result, errAppleAccountLocked
		}
		if usedSavedGSA && !errors.Is(err, storeauth.ErrGSACredentials) && !errors.Is(err, storeauth.ErrGSARateLimit) && storage != nil {
			_ = storage.Remove("gsa-anisette-v1")
		}
		return result, err
	}
	if !gsa.NeedsVerification() {
		return result, errStoreAfterVerification
	}
	return completeVerification(ctx, store, gsa, email, password, readSecret, emit, stage)
}

func completeVerification(ctx context.Context, store loginStore, gsa verificationDelivery, email, password string, read func(string, bool) (string, error), publish func(any), progress func(string)) (appstore.LoginOutput, error) {
	var result appstore.LoginOutput
	state := "method"
	errorCode := ""
	phoneList := []storeauth.GSAPhone{}
	attempts := 0
	for actions := 0; actions < 20; actions++ {
		if e := ctx.Err(); e != nil {
			return result, e
		}
		channel, phoneID, sent := gsa.Delivery()
		publish(map[string]any{"challenge": map[string]any{"state": state, "channel": channel, "phone_id": phoneID, "sent": sent, "phones": phoneList, "retry_after": gsa.Cooldown(), "error": errorCode}})
		line, e := read("enter verification action: ", true)
		if e != nil {
			return result, e
		}
		if e = ctx.Err(); e != nil {
			return result, e
		}
		if len(line) > 512 {
			return result, errArguments
		}
		var action struct {
			Action  string `json:"action"`
			PhoneID int64  `json:"phone_id"`
			Code    string `json:"code"`
		}
		if e = json.Unmarshal([]byte(line), &action); e != nil {
			return result, errArguments
		}
		line = ""
		errorCode = ""
		switch action.Action {
		case "cancel":
			return result, errVerificationCancelled
		case "method":
			state = "method"
			continue
		case "device":
			e = gsa.SendDevice(ctx)
			if e == nil {
				state = "code"
				progress("verification_requested")
			}
		case "sms":
			phoneList, e = gsa.Phones(ctx)
			if e == nil {
				currentChannel, _, alreadySent := gsa.Delivery()
				if alreadySent && currentChannel == "sms" {
					state = "code"
					progress("verification_requested")
				} else {
					state = "phones"
					if len(phoneList) == 0 {
						errorCode = "no_phone_numbers"
					}
				}
			}
		case "send_sms":
			e = gsa.SendSMS(ctx, action.PhoneID)
			if e == nil {
				state = "code"
				progress("verification_requested")
			}
		case "resend":
			if channel == "device" {
				e = gsa.SendDevice(ctx)
			} else if channel == "sms" {
				e = gsa.SendSMS(ctx, phoneID)
			} else {
				e = storeauth.ErrGSAUnsupported
			}
			if e == nil {
				state = "code"
				progress("verification_requested")
			}
		case "verify":
			// Delivery acknowledgements can be lost/malformed although the code
			// reached the user, or Apple can send during Begin. A manually entered
			// code still requires actual Store verification; sent is not an auth gate.
			if len(action.Code) != 6 || strings.IndexFunc(action.Code, func(r rune) bool { return r < '0' || r > '9' }) >= 0 {
				return result, errArguments
			}
			attempts++
			progress("apple_2fa")
			result, e = store.Login(appstore.LoginInput{Email: email, Password: password, AuthCode: action.Code})
			action.Code = ""
			if e == nil {
				return result, nil
			}
			if isAccountLockError(e) {
				return result, errAppleAccountLocked
			}
			if attempts >= 2 {
				return result, storeauth.ErrGSARateLimit
			}
			// No automated new send/login loop. Let the user decide whether to
			// provide another code, change delivery, or cancel.
			state = "code"
			errorCode = "store_not_verified"
			continue
		default:
			return result, errArguments
		}
		if e != nil {
			switch {
			case errors.Is(e, storeauth.ErrGSACooldown):
				errorCode = "cooldown"
			case errors.Is(e, storeauth.ErrGSARateLimit):
				return result, e
			case errors.Is(e, context.DeadlineExceeded):
				return result, e
			default:
				errorCode = "delivery_not_confirmed"
			}
		}
	}
	return result, storeauth.ErrGSARateLimit
}
