//go:build windows

package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/majd/ipatool/v2/internal/storeauth"
	"github.com/majd/ipatool/v2/pkg/appstore"
)

type fakeLoginStore struct {
	calls     []appstore.LoginInput
	reject    bool
	rejectErr error
}

func (f *fakeLoginStore) Login(input appstore.LoginInput) (appstore.LoginOutput, error) {
	f.calls = append(f.calls, input)
	if f.rejectErr != nil {
		return appstore.LoginOutput{}, f.rejectErr
	}
	if f.reject {
		return appstore.LoginOutput{}, errors.New("synthetic Store failure")
	}
	return appstore.LoginOutput{}, nil
}

type fakeDelivery struct {
	channel               string
	id                    int64
	sent                  bool
	deviceCalls, smsCalls int
	fail                  bool
}

func (f *fakeDelivery) Delivery() (string, int64, bool) { return f.channel, f.id, f.sent }
func (f *fakeDelivery) Cooldown() int                   { return 0 }
func (f *fakeDelivery) SendDevice(context.Context) error {
	f.deviceCalls++
	if f.fail {
		return errors.New("synthetic timeout")
	}
	f.channel = "device"
	f.sent = true
	return nil
}
func (f *fakeDelivery) Phones(context.Context) ([]storeauth.GSAPhone, error) {
	return []storeauth.GSAPhone{{ID: 7, Label: "Телефон ••••07"}, {ID: 42, Label: "Телефон ••••42"}}, nil
}
func (f *fakeDelivery) SendSMS(_ context.Context, id int64) error {
	f.smsCalls++
	f.channel = "sms"
	f.id = id
	f.sent = true
	return nil
}

func TestVerificationActionsUseSelectedNumberAndStoreCodeExactlyOnce(t *testing.T) {
	store := &fakeLoginStore{}
	delivery := &fakeDelivery{}
	actions := []string{`{"action":"device"}`, `{"action":"method"}`, `{"action":"sms"}`, `{"action":"send_sms","phone_id":42}`, `{"action":"verify","code":"654321"}`}
	var events []byte
	reads := 0
	read := func(prompt string, masked bool) (string, error) {
		if !masked || prompt != "enter verification action: " {
			t.Fatal("unmasked action")
		}
		if reads >= len(actions) {
			t.Fatal("unexpected prompt")
		}
		line := actions[reads]
		reads++
		return line, nil
	}
	publish := func(value any) {
		encoded, _ := json.Marshal(value)
		events = append(events, encoded...)
		if reads == 3 && !strings.Contains(string(encoded), `"state":"phones"`) {
			t.Fatal("old device send bypassed SMS number selection")
		}
	}
	_, err := completeVerification(context.Background(), store, delivery, "fixture@example.com", "synthetic-password", read, publish, func(string) {})
	if err != nil || len(store.calls) != 1 || store.calls[0].AuthCode != "654321" || delivery.id != 42 || delivery.smsCalls != 1 {
		t.Fatal("incorrect verification routing", err)
	}
	if strings.Contains(string(events), "654321") || strings.Contains(string(events), "synthetic-password") {
		t.Fatal("secret in challenge output")
	}
}
func TestVerificationFailureNeedsExplicitUserAction(t *testing.T) {
	for _, sendFailed := range []bool{false, true} {
		store := &fakeLoginStore{reject: true}
		delivery := &fakeDelivery{fail: sendFailed}
		step := 0
		actions := []string{`{"action":"device"}`, `{"action":"verify","code":"654321"}`, `{"action":"cancel"}`}
		if sendFailed {
			actions = []string{`{"action":"device"}`, `{"action":"cancel"}`}
		}
		read := func(string, bool) (string, error) {
			if step >= len(actions) {
				t.Fatal("automatic retry loop")
			}
			a := actions[step]
			step++
			return a, nil
		}
		var records string
		_, err := completeVerification(context.Background(), store, delivery, "fixture", "synthetic", read, func(v any) { b, _ := json.Marshal(v); records += string(b) }, func(string) {})
		if !errors.Is(err, errVerificationCancelled) || delivery.deviceCalls != 1 {
			t.Fatal("did not stop")
		}
		if sendFailed {
			if len(store.calls) != 0 || !strings.Contains(records, "delivery_not_confirmed") {
				t.Fatal("claimed send/verification despite failure")
			}
		} else {
			if len(store.calls) != 1 || !strings.Contains(records, "store_not_verified") {
				t.Fatal("claimed Store login despite rejection")
			}
		}
	}
}

func TestReceivedCodeIsAcceptedWithoutDeliveryAcknowledgement(t *testing.T) {
	for _, failedSend := range []bool{false, true} {
		store := &fakeLoginStore{}
		delivery := &fakeDelivery{fail: true}
		step := 0
		actions := []string{`{"action":"verify","code":"654321"}`}
		if failedSend {
			actions = append([]string{`{"action":"device"}`}, actions...)
		}
		read := func(string, bool) (string, error) {
			if step >= len(actions) {
				t.Fatal("unexpected resend or prompt")
			}
			line := actions[step]
			step++
			return line, nil
		}
		_, err := completeVerification(context.Background(), store, delivery, "fixture", "synthetic", read, func(any) {}, func(string) {})
		if err != nil || len(store.calls) != 1 || store.calls[0].AuthCode != "654321" || delivery.smsCalls != 0 {
			t.Fatal("received code was blocked", err)
		}
		if failedSend && delivery.deviceCalls != 1 || !failedSend && delivery.deviceCalls != 0 {
			t.Fatal("automatic delivery request")
		}
	}
}

func TestVerificationStopsImmediatelyOnAccountLock(t *testing.T) {
	store := &fakeLoginStore{rejectErr: errors.New("This Apple Account has been locked for security reasons. Visit iforgot.apple.com")}
	delivery := &fakeDelivery{}
	read := func(string, bool) (string, error) {
		return `{"action":"verify","code":"654321"}`, nil
	}
	_, err := completeVerification(context.Background(), store, delivery, "fixture", "synthetic", read, func(any) {}, func(string) {})
	if !errors.Is(err, errAppleAccountLocked) || len(store.calls) != 1 {
		t.Fatalf("expected immediate stop with errAppleAccountLocked after 1 attempt, got err=%v calls=%d", err, len(store.calls))
	}
}

func TestInvalidCredentialsAndPublicErrorMappings(t *testing.T) {
	if !isInvalidCredentialsError(errors.New("Your Apple ID or password was incorrect.")) {
		t.Fatal("expected incorrect password error to be detected")
	}
	if isInvalidCredentialsError(appstore.ErrAuthCodeRequired) {
		t.Fatal("ErrAuthCodeRequired must not be treated as invalid credentials")
	}
	if isInvalidCredentialsError(errors.New("Account locked for security reasons")) {
		t.Fatal("account lock must not be downgraded to invalid credentials")
	}
	for _, tc := range []struct {
		err      error
		wantCode string
	}{
		{err: fmt.Errorf("%w: %w", errPrepareAssets, context.Canceled), wantCode: "prepare_assets_failed"},
		{err: fmt.Errorf("%w: %w", errPrepareRuntime, errors.New("synthetic")), wantCode: "prepare_runtime_failed"},
		{err: storeauth.ErrGSAAccountLocked, wantCode: "apple_account_locked"},
		{err: storeauth.ErrGSACode, wantCode: "verification_code_rejected"},
	} {
		code, _ := publicError(tc.err)
		if code != tc.wantCode {
			t.Fatalf("publicError(%v) code = %q, want %q", tc.err, code, tc.wantCode)
		}
	}
}
