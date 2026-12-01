package appstore

import (
	"encoding/json"
	"errors"
	"github.com/majd/ipatool/v2/pkg/http"
	"github.com/majd/ipatool/v2/pkg/util/machine"
	"go.uber.org/mock/gomock"
	"testing"
)

func TestAcquisitionRefusesUnconfirmedPricingAndIdentity(t *testing.T) {
	for _, app := range []App{
		{ID: 42, BundleID: "fixture.app", Price: 1, PriceKnown: true},
		{ID: 42, BundleID: "fixture.app", Price: 0, PriceKnown: false},
		{ID: 43, BundleID: "fixture.app", PriceKnown: true},
		{ID: 42, BundleID: "other.app", PriceKnown: true},
	} {
		ctrl := gomock.NewController(t)
		search := http.NewMockClient[searchResult](ctrl)
		purchase := http.NewMockClient[purchaseResult](ctrl)
		search.EXPECT().Send(gomock.Any()).Return(http.Result[searchResult]{StatusCode: 200, Data: searchResult{Results: []App{app}}}, nil)
		store := &appstore{searchClient: search, purchaseClient: purchase, storefrontCountryCodes: testStorefrontCountryCodes()}
		_, err := store.AcquireFree(LookupInput{AppID: 42, BundleID: "fixture.app", Platform: PlatformIPhone, Account: Account{StoreFront: "143441"}})
		if !errors.Is(err, ErrFreeOnly) {
			t.Fatalf("unexpected result: %v", err)
		}
		ctrl.Finish()
	}
}

func TestAcquisitionUsesZeroPriceWithoutAgeAssertionsOrArcadeRetry(t *testing.T) {
	for _, unavailable := range []bool{false, true} {
		ctrl := gomock.NewController(t)
		search := http.NewMockClient[searchResult](ctrl)
		purchase := http.NewMockClient[purchaseResult](ctrl)
		device := machine.NewMockMachine(ctrl)
		search.EXPECT().Send(gomock.Any()).Return(http.Result[searchResult]{StatusCode: 200, Data: searchResult{Results: []App{{ID: 42, BundleID: "fixture.app", PriceKnown: true}}}}, nil)
		device.EXPECT().MacAddress().Return("00:11:22:33:44:55", nil)
		purchase.EXPECT().Send(gomock.Any()).DoAndReturn(func(req http.Request) (http.Result[purchaseResult], error) {
			data := req.Payload.(*http.XMLPayload).Content
			if data["price"] != "0" || data["buyWithoutAuthorization"] != "false" || data["pricingParameters"] != PricingParameterAppStore {
				t.Fatal("unsafe acquisition request")
			}
			if _, present := data["hasDoneAgeCheck"]; present {
				t.Fatal("unexpected age assertion")
			}
			if unavailable {
				return http.Result[purchaseResult]{StatusCode: 200, Data: purchaseResult{FailureType: FailureTypeTemporarilyUnavailable}}, nil
			}
			return http.Result[purchaseResult]{StatusCode: 200, Data: purchaseResult{JingleDocType: "purchaseSuccess"}}, nil
		}).Times(1)
		store := &appstore{searchClient: search, purchaseClient: purchase, machine: device, storefrontCountryCodes: testStorefrontCountryCodes()}
		_, err := store.AcquireFree(LookupInput{AppID: 42, BundleID: "fixture.app", Platform: PlatformIPhone, Account: Account{StoreFront: "143441"}})
		if unavailable && !errors.Is(err, ErrAcquireNeedsStore) || !unavailable && err != nil {
			t.Fatalf("unexpected result: %v", err)
		}
		ctrl.Finish()
	}
}

func TestPriceMustBeExplicitlyPresent(t *testing.T) {
	for _, sample := range []struct {
		json  string
		known bool
	}{{`{"price":0}`, true}, {`{"price":null}`, false}, {`{}`, false}} {
		var app App
		if err := json.Unmarshal([]byte(sample.json), &app); err != nil {
			t.Fatal(err)
		}
		if app.PriceKnown != sample.known {
			t.Fatal("missing price treated as confirmed free")
		}
	}
}

func TestRetiredGlobalStorefrontListResolvesExactRegion(t *testing.T) {
	ctrl := gomock.NewController(t)
	client := http.NewMockClient[[]byte](ctrl)
	client.EXPECT().Send(gomock.Any()).Return(http.Result[[]byte]{StatusCode: 404}, nil)
	client.EXPECT().Send(gomock.Any()).DoAndReturn(func(req http.Request) (http.Result[[]byte], error) {
		if req.Headers["X-Apple-Store-Front"] != "143469-2,29" {
			t.Fatal("wrong storefront queried")
		}
		return http.Result[[]byte]{StatusCode: 200, Data: storefrontGenreFixture("143469", "RU")}, nil
	})
	store := &appstore{storefrontClient: client}
	country, err := store.countryCodeFromStoreFront("143469-1,34")
	if err != nil || country != "RU" {
		t.Fatalf("region not resolved: %s %v", country, err)
	}
}
