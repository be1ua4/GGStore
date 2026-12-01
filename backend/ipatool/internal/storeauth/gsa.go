package storeauth

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"howett.net/plist"
)

var (
	ErrGSAProtocol      = errors.New("invalid Apple verification protocol response")
	ErrGSAUnsupported   = errors.New("unsupported Apple verification method")
	ErrGSACredentials   = errors.New("Apple rejected credentials")
	ErrGSACode          = errors.New("Apple rejected verification code")
	ErrGSACooldown      = errors.New("wait before requesting another verification code")
	ErrGSARateLimit     = errors.New("Apple rate limited verification requests")
	ErrGSAAccountLocked = errors.New("Apple Account locked or disabled")
)

const gsaBase = "https://gsa.apple.com"

// Compatibility identity, not a claim about the Windows host. Apple does not
// publish this protocol; changes require compatibility testing before release.
const gsaClientInfo = "<MacBookPro18,3> <Mac OS X;26.6;25F84> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"

type GSAHeaders func(context.Context) (http.Header, error)
type GSAPhone struct {
	ID    int64  `json:"id"`
	Label string `json:"label"`
}
type GSA struct {
	client                             *http.Client
	headers                            GSAHeaders
	dsid, identityToken, pet, authType string
	lastSend, timeStarted              time.Time
	channel                            string
	phoneID                            int64
	sent                               bool
	phones                             []GSAPhone
	now                                func() time.Time
}

func NewGSA(client *http.Client, headers GSAHeaders) *GSA {
	copy := *client
	copy.Timeout = 30 * time.Second
	copy.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	return &GSA{client: &copy, headers: headers, now: time.Now, timeStarted: time.Now()}
}

// GSAHTTPError intentionally contains only public status/action codes.
type GSAHTTPError struct {
	Status int
	Action string
}

func (e *GSAHTTPError) Error() string {
	return fmt.Sprintf("Apple verification %s failed (HTTP %d)", e.Action, e.Status)
}

func (g *GSA) request(ctx context.Context, method, path, format string, body []byte, headers http.Header) (int, http.Header, []byte, error) {
	if len(body) > 1<<20 {
		return 0, nil, nil, ErrGSAProtocol
	}
	u, err := url.Parse(gsaBase + path)
	if err != nil || u.Scheme != "https" || u.Host != "gsa.apple.com" || u.User != nil {
		return 0, nil, nil, ErrGSAProtocol
	}
	send := func() (*http.Response, error) {
		request, reqErr := http.NewRequestWithContext(ctx, method, u.String(), bytes.NewReader(body))
		if reqErr != nil {
			return nil, ErrGSAProtocol
		}
		request.Header = headers.Clone()
		request.Header.Set("Content-Type", format)
		request.Header.Set("Accept", format)
		return g.client.Do(request)
	}
	response, err := send()
	if isUnknownAuthority(err) {
		if rootErr := installAppleRoot(ctx, g.client); rootErr != nil {
			return 0, nil, nil, fmt.Errorf("install Apple provisioning root: %w", rootErr)
		}
		response, err = send()
	}
	if err != nil {
		return 0, nil, nil, err
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, (1<<20)+1))
	if err != nil {
		return 0, nil, nil, err
	}
	if len(data) > 1<<20 {
		return 0, nil, nil, ErrGSAProtocol
	}
	if response.StatusCode == 429 {
		return response.StatusCode, nil, nil, ErrGSARateLimit
	}
	if response.StatusCode < 200 || response.StatusCode >= 300 {
		return response.StatusCode, nil, nil, &GSAHTTPError{response.StatusCode, "request"}
	}
	return response.StatusCode, response.Header, data, nil
}
func gsaStatus(data map[string]any) error {
	status := data
	if nested, ok := data["Status"].(map[string]any); ok {
		status = nested
	}
	ec, ok := gsaInt(status["ec"])
	if !ok {
		return ErrGSAProtocol
	}
	if ec != 0 {
		switch ec {
		case -21669:
			return ErrGSACode
		case -22406, -20209:
			return ErrGSAAccountLocked
		case -20101, -22421:
			return ErrGSACredentials
		default:
			if em, ok := status["em"].(string); ok {
				lower := strings.ToLower(em)
				for _, token := range []string{"locked", "disabled", "iforgot.apple.com", "security reasons", "заблокир", "отключ"} {
					if strings.Contains(lower, token) {
						return ErrGSAAccountLocked
					}
				}
			}
			return ErrGSAUnsupported
		}
	}
	return nil
}
func gsaInt(v any) (int64, bool) {
	switch x := v.(type) {
	case int64:
		return x, true
	case uint64:
		if x < 1<<63 {
			return int64(x), true
		}
	case int:
		return int64(x), true
	case float64:
		if x >= 0 && x < 1<<53 && x == float64(int64(x)) {
			return int64(x), true
		}
	case json.Number:
		n, e := x.Int64()
		return n, e == nil
	}
	return 0, false
}
func (g *GSA) exchange(ctx context.Context, payload map[string]any, headers http.Header) (map[string]any, error) {
	body, err := plist.Marshal(map[string]any{"Header": map[string]any{"Version": "1.0.1"}, "Request": payload}, plist.XMLFormat)
	if err != nil {
		return nil, ErrGSAProtocol
	}
	_, _, data, err := g.request(ctx, "POST", "/grandslam/GsService2", "text/x-xml-plist", body, headers)
	if err != nil {
		return nil, err
	}
	defer clear(data)
	var envelope struct {
		Response map[string]any `plist:"Response"`
	}
	if _, err = plist.Unmarshal(data, &envelope); err != nil {
		return nil, ErrGSAProtocol
	}
	if err = gsaStatus(envelope.Response); err != nil {
		return nil, err
	}
	return envelope.Response, nil
}

func (g *GSA) Begin(ctx context.Context, username, password string) error {
	if username == "" || len(username) > 320 || password == "" || len(password) > 4096 {
		return ErrGSACredentials
	}
	s, err := newGSASRP()
	if err != nil {
		return err
	}
	defer s.close()
	headers, err := g.headers(ctx)
	if err != nil {
		return err
	}
	headers.Set("User-Agent", "AuthKit/1 (Macintosh; OS X 26.6) (com.apple.dt.Xcode/26.0)")
	headers.Set("X-MMe-Client-Info", gsaClientInfo)
	cpd := map[string]any{"bootstrap": true, "icscrec": true, "pbe": false, "prkgen": true, "svct": "iTunes", "loc": "en_US"}
	for _, key := range []string{"X-Apple-I-MD", "X-Apple-I-MD-M", "X-Apple-I-MD-LU", "X-Apple-I-MD-RINFO", "X-Mme-Device-Id", "X-Apple-I-SRL-NO", "X-Apple-I-Client-Time", "X-Apple-I-TimeZone", "X-Apple-Locale"} {
		if value := headers.Get(key); value != "" {
			cpd[key] = value
		}
	}
	if routing, err := strconv.ParseUint(headers.Get("X-Apple-I-MD-RINFO"), 10, 64); err == nil {
		cpd["X-Apple-I-MD-RINFO"] = routing
	}
	username = strings.ToLower(strings.TrimSpace(username))
	first, err := g.exchange(ctx, map[string]any{"o": "init", "u": username, "A2k": s.A, "ps": []string{"s2k", "s2k_fo"}, "cpd": cpd}, headers)
	if err != nil {
		return err
	}
	salt, ok1 := first["s"].([]byte)
	B, ok2 := first["B"].([]byte)
	iterations, ok3 := gsaInt(first["i"])
	continuation, ok4 := first["c"].(string)
	if !ok1 || !ok2 || !ok3 || !ok4 || len(continuation) > 65536 {
		return ErrGSAProtocol
	}
	scheme, _ := first["sp"].(string)
	derived, err := passwordKey(password, salt, int(iterations), scheme)
	if err != nil {
		return err
	}
	defer clear(derived)
	proof, err := s.finish(username, derived, salt, B)
	if err != nil {
		return err
	}
	defer clear(proof)
	second, err := g.exchange(ctx, map[string]any{"o": "complete", "u": username, "c": continuation, "M1": proof, "cpd": cpd}, headers)
	if err != nil {
		return err
	}
	serverProof, ok := second["M2"].([]byte)
	if !ok || !s.verify(serverProof) {
		return ErrGSAProtocol
	}
	encrypted, ok := second["spd"].([]byte)
	if !ok {
		return ErrGSAProtocol
	}
	plain, err := s.decrypt(encrypted)
	if err != nil {
		return err
	}
	defer clear(plain)
	var payload map[string]any
	if _, err = plist.Unmarshal(plain, &payload); err != nil {
		return ErrGSAProtocol
	}
	g.dsid, _ = payload["adsid"].(string)
	if g.dsid == "" {
		g.dsid, _ = payload["dsid"].(string)
	}
	token, _ := payload["GsIdmsToken"].(string)
	if g.dsid == "" || token == "" || len(g.dsid) > 128 || len(token) > 65536 {
		return ErrGSAProtocol
	}
	g.identityToken = base64.StdEncoding.EncodeToString([]byte(g.dsid + ":" + token))
	if tokens, ok := payload["t"].(map[string]any); ok {
		if pet, ok := tokens["com.apple.gs.idms.pet"].(map[string]any); ok {
			g.pet, _ = pet["token"].(string)
		}
	}
	status, ok := second["Status"].(map[string]any)
	if !ok {
		return ErrGSAProtocol
	}
	g.authType, _ = status["au"].(string)
	if g.authType != "trustedDeviceSecondaryAuth" && g.authType != "secondaryAuth" && g.authType != "" && g.pet == "" {
		return ErrGSAUnsupported
	}
	if g.authType == "" && g.pet == "" {
		return ErrGSAProtocol
	}
	return nil
}

func (g *GSA) NeedsVerification() bool {
	return g.authType == "trustedDeviceSecondaryAuth" || g.authType == "secondaryAuth"
}
func (g *GSA) PET() string { return g.pet }
func (g *GSA) Close()      { g.identityToken = ""; g.pet = ""; g.dsid = ""; g.phones = nil; g.sent = false }
func (g *GSA) verificationHeaders(ctx context.Context) (http.Header, error) {
	if g.identityToken == "" || g.now().Sub(g.timeStarted) > 10*time.Minute {
		return nil, ErrGSAProtocol
	}
	h, err := g.headers(ctx)
	if err != nil {
		return nil, err
	}
	h.Set("X-Apple-Identity-Token", g.identityToken)
	h.Set("User-Agent", "Xcode")
	h.Set("X-Xcode-Version", "26.0")
	h.Set("X-Apple-App-Info", "com.apple.gs.xcode.auth")
	h.Set("X-MMe-Client-Info", gsaClientInfo)
	h.Set("Accept-Language", "en-us")
	return h, nil
}
func (g *GSA) Cooldown() int {
	remaining := 30*time.Second - g.now().Sub(g.lastSend)
	if remaining <= 0 {
		return 0
	}
	return int(remaining.Seconds()) + 1
}
func (g *GSA) sendAllowed() error {
	if !g.NeedsVerification() {
		return ErrGSAUnsupported
	}
	if g.Cooldown() > 0 {
		return ErrGSACooldown
	}
	return nil
}

func (g *GSA) SendDevice(ctx context.Context) error {
	if err := g.sendAllowed(); err != nil {
		return err
	}
	h, err := g.verificationHeaders(ctx)
	if err != nil {
		return err
	}
	// Consume cooldown on an attempted send too: a lost response must not
	// trigger automatic duplicate pushes or SMS charges.
	g.lastSend = g.now()
	g.sent = false
	_, _, data, err := g.request(ctx, "GET", "/auth/verify/trusteddevice", "text/x-xml-plist", nil, h)
	if err != nil {
		return err
	}
	if len(data) > 0 {
		var response map[string]any
		if _, e := plist.Unmarshal(data, &response); e != nil {
			return ErrGSAProtocol
		}
		if e := gsaStatus(response); e != nil {
			return e
		}
	}
	g.channel = "device"
	g.phoneID = 0
	g.sent = true
	return nil
}

func (g *GSA) Phones(ctx context.Context) ([]GSAPhone, error) {
	if len(g.phones) > 0 {
		return append([]GSAPhone(nil), g.phones...), nil
	}
	if g.Cooldown() > 0 {
		return nil, ErrGSACooldown
	}
	h, err := g.verificationHeaders(ctx)
	if err != nil {
		return nil, err
	}
	// This GET may send SMS (HTTP 201), even if its response is lost.
	g.lastSend = g.now()
	status, _, data, err := g.request(ctx, "GET", "/auth", "application/json", nil, h)
	if err != nil {
		return nil, err
	}
	if status != 200 && status != 201 {
		return nil, ErrGSAProtocol
	}
	var reply struct {
		TrustedPhoneNumbers []struct {
			ID     int64  `json:"id"`
			Last   string `json:"lastTwoDigits"`
			Number string `json:"numberWithDialCode"`
		} `json:"trustedPhoneNumbers"`
	}
	if err = json.Unmarshal(data, &reply); err != nil || len(reply.TrustedPhoneNumbers) > 20 {
		return nil, ErrGSAProtocol
	}
	g.phones = nil
	ids := map[int64]bool{}
	for _, p := range reply.TrustedPhoneNumbers {
		if p.ID <= 0 || ids[p.ID] {
			continue
		}
		ids[p.ID] = true
		digits := ""
		for _, r := range p.Last {
			if r >= '0' && r <= '9' {
				digits += string(r)
			}
		}
		if len(digits) < 2 {
			for _, r := range p.Number {
				if r >= '0' && r <= '9' {
					digits += string(r)
				}
			}
		}
		if len(digits) > 2 {
			digits = digits[len(digits)-2:]
		}
		g.phones = append(g.phones, GSAPhone{p.ID, "Телефон ••••" + digits})
	}
	// 201 can mean a side-effect SMS was already sent. Bind it only when the
	// target is unambiguous; never guess phone ID 1 or issue a duplicate send.
	if status == 201 {
		g.lastSend = g.now()
		g.sent = false
		if len(g.phones) == 1 {
			g.channel = "sms"
			g.phoneID = g.phones[0].ID
			g.sent = true
		}
	} else {
		// A complete 200 discovery response confirms that no side-effect SMS
		// was sent, so the user can now explicitly request the selected number.
		g.lastSend = time.Time{}
	}
	return append([]GSAPhone(nil), g.phones...), nil
}
func (g *GSA) SendSMS(ctx context.Context, id int64) error {
	known := false
	for _, phone := range g.phones {
		known = known || phone.ID == id
	}
	if !known {
		return ErrGSAUnsupported
	}
	if err := g.sendAllowed(); err != nil {
		return err
	}
	h, err := g.verificationHeaders(ctx)
	if err != nil {
		return err
	}
	body, _ := json.Marshal(map[string]any{"phoneNumber": map[string]any{"id": id}, "mode": "sms"})
	g.lastSend = g.now()
	g.sent = false
	_, _, data, err := g.request(ctx, "PUT", "/auth/verify/phone/", "application/json", body, h)
	if err != nil {
		return err
	}
	if len(data) > 0 {
		var reply map[string]json.RawMessage
		if e := json.Unmarshal(data, &reply); e != nil {
			return ErrGSAProtocol
		}
		if raw, found := reply["serviceErrors"]; found && string(raw) != "null" {
			var failures []any
			if e := json.Unmarshal(raw, &failures); e != nil {
				return ErrGSAProtocol
			}
			if len(failures) > 0 {
				return ErrGSAUnsupported
			}
		}
	}
	g.channel = "sms"
	g.phoneID = id
	g.sent = true
	return nil
}
func (g *GSA) Delivery() (string, int64, bool) { return g.channel, g.phoneID, g.sent }
func (g *GSA) Verify(ctx context.Context, code string) error {
	if !g.sent || len(code) != 6 || strings.IndexFunc(code, func(r rune) bool { return r < '0' || r > '9' }) >= 0 {
		return ErrGSACode
	}
	h, err := g.verificationHeaders(ctx)
	if err != nil {
		return err
	}
	method, path, format := "GET", "/grandslam/GsService2/validate", "text/x-xml-plist"
	var body []byte
	if g.channel == "sms" {
		method, path, format = "POST", "/auth/verify/phone/securitycode", "application/json"
		body, _ = json.Marshal(map[string]any{"phoneNumber": map[string]any{"id": g.phoneID}, "mode": "sms", "securityCode": map[string]any{"code": code}})
	} else {
		h.Set("security-code", code)
	}
	_, responseHeaders, data, err := g.request(ctx, method, path, format, body, h)
	clear(body)
	if err != nil {
		return err
	}
	if token := responseHeaders.Get("X-Apple-PE-Token"); token != "" {
		g.pet = token
		g.sent = false
		g.authType = ""
		return nil
	}
	var result map[string]any
	if format == "application/json" {
		err = json.Unmarshal(data, &result)
	} else {
		_, err = plist.Unmarshal(data, &result)
	}
	if err != nil {
		return ErrGSAProtocol
	}
	if err = gsaStatus(result); err != nil {
		return err
	}
	g.sent = false
	g.authType = ""
	return nil
}
