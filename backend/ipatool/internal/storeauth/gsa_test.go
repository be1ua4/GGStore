package storeauth

import (
	"bytes"
	"context"
	"crypto/pbkdf2"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"math/big"
	"net/http"
	"strings"
	"testing"
	"time"

	"howett.net/plist"
)

type gsaRoundTrip func(*http.Request) (*http.Response, error)

func (f gsaRoundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func fakeReply(status int, body []byte) *http.Response {
	return &http.Response{StatusCode: status, Header: make(http.Header), Body: io.NopCloser(bytes.NewReader(body))}
}
func testHeaders(context.Context) (http.Header, error) { return make(http.Header), nil }
func testGSA(transport gsaRoundTrip) *GSA {
	g := NewGSA(&http.Client{Transport: transport}, testHeaders)
	g.identityToken = base64.StdEncoding.EncodeToString([]byte("synthetic-dsid:synthetic-token"))
	g.authType = "trustedDeviceSecondaryAuth"
	return g
}
func TestGSADeviceSendCooldownAndRedirect(t *testing.T) {
	now := time.Now()
	calls := 0
	g := testGSA(func(r *http.Request) (*http.Response, error) {
		calls++
		if r.URL.String() != "https://gsa.apple.com/auth/verify/trusteddevice" || r.Method != "GET" || r.Header.Get("X-Apple-Identity-Token") == "" {
			t.Fatal("wrong request")
		}
		return fakeReply(204, nil), nil
	})
	g.now = func() time.Time { return now }
	if e := g.SendDevice(context.Background()); e != nil {
		t.Fatal(e)
	}
	if channel, _, sent := g.Delivery(); channel != "device" || !sent {
		t.Fatal("no accepted delivery")
	}
	if e := g.SendDevice(context.Background()); !errors.Is(e, ErrGSACooldown) || calls != 1 {
		t.Fatal("duplicate send")
	}
	now = now.Add(31 * time.Second)
	if e := g.SendDevice(context.Background()); e != nil || calls != 2 {
		t.Fatal("resend failed")
	}
	redirected := testGSA(func(r *http.Request) (*http.Response, error) {
		if r.URL.Host != "gsa.apple.com" {
			t.Fatal("identity leaked to redirect")
		}
		reply := fakeReply(302, nil)
		reply.Header.Set("Location", "https://attacker.invalid/collect")
		return reply, nil
	})
	if e := redirected.SendDevice(context.Background()); e == nil {
		t.Fatal("accepted redirect")
	}
	if _, _, sent := redirected.Delivery(); sent {
		t.Fatal("false sent status")
	}
}
func TestGSASMSTrustedIDsAndMaskedPhoneOnly(t *testing.T) {
	now := time.Now()
	calls := 0
	g := testGSA(func(r *http.Request) (*http.Response, error) {
		calls++
		if r.Method == "GET" && r.URL.Path == "/auth" {
			return fakeReply(200, []byte(`{"trustedPhoneNumbers":[{"id":7,"numberWithDialCode":"+12345678907","lastTwoDigits":"07"},{"id":42,"lastTwoDigits":"42"}]}`)), nil
		}
		if r.Method != "PUT" || r.URL.Path != "/auth/verify/phone/" {
			t.Fatal("wrong SMS endpoint")
		}
		var body struct {
			Phone struct {
				ID int64 `json:"id"`
			} `json:"phoneNumber"`
			Mode string `json:"mode"`
		}
		if e := json.NewDecoder(r.Body).Decode(&body); e != nil || body.Phone.ID != 42 || body.Mode != "sms" {
			t.Fatal("wrong SMS target")
		}
		return fakeReply(200, []byte(`{"serviceErrors":[]}`)), nil
	})
	g.now = func() time.Time { return now }
	phones, e := g.Phones(context.Background())
	if e != nil || len(phones) != 2 || phones[0].ID != 7 || phones[0].Label != "Телефон ••••07" {
		t.Fatal("wrong phone parsing")
	}
	data, _ := json.Marshal(phones)
	if strings.Contains(string(data), "123456789") {
		t.Fatal("full number exposed")
	}
	if e = g.SendSMS(context.Background(), 1); !errors.Is(e, ErrGSAUnsupported) || calls != 1 {
		t.Fatal("guessed phone ID allowed")
	}
	now = now.Add(31 * time.Second)
	if e = g.SendSMS(context.Background(), 42); e != nil {
		t.Fatal(e)
	}
	channel, id, sent := g.Delivery()
	if channel != "sms" || id != 42 || !sent || calls != 2 {
		t.Fatal("incorrect SMS state")
	}
}
func TestGSA201AndFailuresNeverAutoSendAgain(t *testing.T) {
	for _, many := range []bool{false, true} {
		body := `{"trustedPhoneNumbers":[{"id":7,"lastTwoDigits":"07"}]}`
		if many {
			body = `{"trustedPhoneNumbers":[{"id":7},{"id":42}]}`
		}
		calls := 0
		g := testGSA(func(*http.Request) (*http.Response, error) { calls++; return fakeReply(201, []byte(body)), nil })
		if _, e := g.Phones(context.Background()); e != nil {
			t.Fatal(e)
		}
		_, id, sent := g.Delivery()
		if many && sent || !many && (!sent || id != 7) {
			t.Fatal("ambiguous 201 target")
		}
		if _, e := g.Phones(context.Background()); e != nil || calls != 1 {
			t.Fatal("discovery resent SMS")
		}
		if e := g.SendSMS(context.Background(), 7); !errors.Is(e, ErrGSACooldown) || calls != 1 {
			t.Fatal("duplicate SMS after 201")
		}
	}
	for _, status := range []int{401, 403, 429, 500} {
		g := testGSA(func(*http.Request) (*http.Response, error) {
			return fakeReply(status, []byte("password=synthetic-secret")), nil
		})
		err := g.SendDevice(context.Background())
		if err == nil || strings.Contains(err.Error(), "synthetic-secret") {
			t.Fatal("unsafe failure")
		}
		if status == 429 && !errors.Is(err, ErrGSARateLimit) {
			t.Fatal("lost rate limit")
		}
		if _, _, sent := g.Delivery(); sent {
			t.Fatal("false sent on HTTP failure")
		}
	}
	g := testGSA(func(*http.Request) (*http.Response, error) {
		return fakeReply(200, []byte("<html>not a verification response</html>")), nil
	})
	if e := g.SendDevice(context.Background()); !errors.Is(e, ErrGSAProtocol) {
		t.Fatal("accepted HTML")
	}
}

// Test-only, variable-time server math independently checks the random client
// ephemeral and M1, then supplies a valid (or tampered) server M2/SPD.
func TestGSABeginServerProofAndNoPlaintextPassword(t *testing.T) {
	for _, tampered := range []bool{false, true} {
		t.Run(map[bool]string{false: "valid", true: "tampered"}[tampered], func(t *testing.T) {
			ctx := context.Background()
			username, password := "fixture@example.com", "synthetic-password-never-a-real-account"
			salt := []byte("synthetic-salt-01")
			p0 := sha256.Sum256([]byte(password))
			p, _ := pbkdf2.Key(sha256.New, string(p0[:]), salt, 17, 32)
			H := func(v ...[]byte) []byte {
				h := sha256.New()
				for _, b := range v {
					h.Write(b)
				}
				return h.Sum(nil)
			}
			n := new(big.Int).SetBytes(unhex(t, srpNHex))
			g2 := big.NewInt(2)
			pad := make([]byte, 256)
			pad[255] = 2
			k := new(big.Int).SetBytes(H(n.Bytes(), pad))
			x := new(big.Int).SetBytes(H(salt, H([]byte(":"), p)))
			v := new(big.Int).Exp(g2, x, n)
			b := new(big.Int).SetBytes(H([]byte("synthetic server private")))
			B := new(big.Int).Mul(k, v)
			B.Add(B, new(big.Int).Exp(g2, b, n)).Mod(B, n)
			var expectedM1, M2, key []byte
			calls := 0
			client := &http.Client{Transport: gsaRoundTrip(func(r *http.Request) (*http.Response, error) {
				calls++
				if r.URL.Host != "gsa.apple.com" || r.URL.Scheme != "https" {
					t.Fatal("non-Apple request")
				}
				body, _ := io.ReadAll(r.Body)
				if bytes.Contains(body, []byte(password)) {
					t.Fatal("SRP sent plaintext password")
				}
				var envelope struct {
					Request map[string]any `plist:"Request"`
				}
				if _, e := plist.Unmarshal(body, &envelope); e != nil {
					t.Fatal(e)
				}
				req := envelope.Request
				var reply map[string]any
				if calls == 1 {
					if req["o"] != "init" || req["u"] != username {
						t.Fatal("wrong init")
					}
					A := req["A2k"].([]byte)
					u := new(big.Int).SetBytes(H(A, B.Bytes()))
					base := new(big.Int).Mul(new(big.Int).SetBytes(A), new(big.Int).Exp(v, u, n))
					base.Mod(base, n)
					shared := new(big.Int).Exp(base, b, n)
					key = H(shared.Bytes())
					hn, hg := H(n.Bytes()), H(pad)
					for i := range hn {
						hn[i] ^= hg[i]
					}
					expectedM1 = H(hn, H([]byte(username)), salt, A, B.Bytes(), key)
					M2 = H(A, expectedM1, key)
					reply = map[string]any{"Status": map[string]any{"ec": 0}, "s": salt, "B": B.Bytes(), "i": 17, "c": "synthetic-continuation", "sp": "s2k"}
				} else if calls == 2 {
					if req["o"] != "complete" || !bytes.Equal(req["M1"].([]byte), expectedM1) {
						t.Fatal("client failed independent server proof")
					}
					payload, _ := plist.Marshal(map[string]any{"adsid": "synthetic-dsid", "GsIdmsToken": "synthetic-token"}, plist.XMLFormat)
					if tampered {
						M2[0] ^= 1
					}
					reply = map[string]any{"Status": map[string]any{"ec": 0, "au": "trustedDeviceSecondaryAuth"}, "M2": M2, "spd": encryptSyntheticSPD(key, payload)}
				} else {
					t.Fatal("unexpected additional request")
				}
				encoded, _ := plist.Marshal(map[string]any{"Response": reply}, plist.XMLFormat)
				return fakeReply(200, encoded), nil
			})}
			session := NewGSA(client, testHeaders)
			defer session.Close()
			err := session.Begin(ctx, username, password)
			if tampered {
				if !errors.Is(err, ErrGSAProtocol) || session.identityToken != "" {
					t.Fatal("trusted tampered server")
				}
			} else {
				if err != nil || !session.NeedsVerification() || session.identityToken == "" {
					t.Fatal("valid session rejected", err)
				}
			}
			if calls != 2 {
				t.Fatal("unexpected handshake requests")
			}
		})
	}
}

func TestGSAStatusAccountLockDetection(t *testing.T) {
	for _, tc := range []struct {
		name string
		ec   int64
		em   string
		want error
	}{
		{name: "code_22406", ec: -22406, em: "", want: ErrGSAAccountLocked},
		{name: "code_20209", ec: -20209, em: "", want: ErrGSAAccountLocked},
		{name: "em_locked_no_leak", ec: -20200, em: "This Apple Account has been locked for security reasons. Visit iforgot.apple.com", want: ErrGSAAccountLocked},
		{name: "bad_creds", ec: -20101, em: "Your Apple ID or password was incorrect.", want: ErrGSACredentials},
		{name: "bad_code", ec: -21669, em: "Incorrect verification code.", want: ErrGSACode},
	} {
		t.Run(tc.name, func(t *testing.T) {
			err := gsaStatus(map[string]any{"Status": map[string]any{"ec": tc.ec, "em": tc.em}})
			if !errors.Is(err, tc.want) {
				t.Fatalf("gsaStatus(ec=%d) = %v, want %v", tc.ec, err, tc.want)
			}
			if tc.em != "" && strings.Contains(err.Error(), "iforgot.apple.com") {
				t.Fatalf("gsaStatus leaked upstream message: %v", err)
			}
		})
	}
}
