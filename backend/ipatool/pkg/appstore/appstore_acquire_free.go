package appstore

import (
	"errors"
	"github.com/majd/ipatool/v2/pkg/http"
	"strings"
)

var ErrFreeOnly = errors.New("only confirmed free iPhone apps can be acquired")
var ErrAcquireNeedsStore = errors.New("acquisition requires App Store interaction")

// Acquisition is explicitly requested, rechecks catalog pricing, sends price=0,
// never retries with Arcade and makes no age/terms acceptance assertions.
func (t *appstore) AcquireFree(input LookupInput) (App, error) {
	if input.AppID <= 0 || input.Platform != PlatformIPhone {
		return App{}, ErrFreeOnly
	}
	found, err := t.Lookup(input)
	if err != nil {
		return App{}, err
	}
	app := found.App
	if app.ID != input.AppID || app.BundleID == "" || !app.PriceKnown || app.Price != 0 {
		return App{}, ErrFreeOnly
	}
	if input.BundleID != "" && app.BundleID != input.BundleID {
		return App{}, ErrFreeOnly
	}
	mac, err := t.machine.MacAddress()
	if err != nil {
		return App{}, err
	}
	guid := strings.ReplaceAll(strings.ToUpper(mac), ":", "")
	req := t.purchaseRequest(input.Account, app, input.Account.StoreFront, guid, PricingParameterAppStore)
	payload := req.Payload.(*http.XMLPayload).Content
	delete(payload, "hasDoneAgeCheck")
	delete(payload, "hasAskedToFulfillPreorder")
	payload["buyWithoutAuthorization"] = "false"
	result, err := t.purchaseClient.Send(req)
	if err != nil {
		return App{}, err
	}
	switch result.Data.FailureType {
	case FailureTypePasswordTokenExpired, FailureTypeSignInRequired, FailureTypeDeviceVerificationFailed:
		return App{}, ErrPasswordTokenExpired
	case FailureTypeLicenseAlreadyExists:
		return app, nil
	}
	if result.StatusCode != 200 || result.Data.FailureType != "" || result.Data.JingleDocType != "purchaseSuccess" || result.Data.Status != 0 {
		return App{}, ErrAcquireNeedsStore
	}
	return app, nil
}
