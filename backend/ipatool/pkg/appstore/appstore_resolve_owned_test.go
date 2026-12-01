package appstore

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/majd/ipatool/v2/pkg/http"
	"github.com/majd/ipatool/v2/pkg/util/machine"
	"go.uber.org/mock/gomock"
	"strings"
	"testing"
)

func TestResolveOwnedUsesRedownloadWithoutPurchaseOrTransfer(t *testing.T) {
	for _, scenario := range []string{"available", "no_license", "expired", "wrong_id", "no_url"} {
		t.Run(scenario, func(t *testing.T) {
			ctrl := gomock.NewController(t)
			defer ctrl.Finish()
			client := http.NewMockClient[downloadResult](ctrl)
			mac := machine.NewMockMachine(ctrl)
			mac.EXPECT().MacAddress().Return("00:11:22:33:44:55", nil)
			metadata := map[string]any{"itemId": int64(42), "itemName": "Fixture", "softwareVersionBundleId": "fixture.app", "bundleShortVersionString": "1.0", "passwordToken": "fixture-secret"}
			result := downloadResult{Items: []downloadItemResult{{URL: "https://iosapps.itunes.apple.com/private?token=fixture-secret", Metadata: metadata}}}
			switch scenario {
			case "no_license":
				result = downloadResult{FailureType: FailureTypeLicenseNotFound}
			case "expired":
				result = downloadResult{FailureType: FailureTypePasswordTokenExpired}
			case "wrong_id":
				metadata["itemId"] = int64(43)
			case "no_url":
				result.Items[0].URL = ""
			}
			client.EXPECT().Send(gomock.Any()).Do(func(req http.Request) {
				if strings.Contains(req.URL, "purchaseProduct") {
					t.Fatal("acquired license")
				}
			}).Return(http.Result[downloadResult]{StatusCode: 200, Data: result}, nil)
			store := &appstore{downloadClient: client, machine: mac}
			app, err := store.ResolveOwnedApp(context.Background(), Account{Pod: "42"}, 42)
			switch scenario {
			case "available":
				if err != nil || app.ID != 42 {
					t.Fatal("valid entitlement rejected", err)
				}
				encoded, _ := json.Marshal(app)
				if strings.Contains(string(encoded), "fixture-secret") {
					t.Fatal("signed URL or token leaked")
				}
			case "no_license":
				if !errors.Is(err, ErrLicenseRequired) {
					t.Fatal(err)
				}
			case "expired":
				if !errors.Is(err, ErrPasswordTokenExpired) {
					t.Fatal(err)
				}
			default:
				if !errors.Is(err, ErrRedownloadUnavailable) {
					t.Fatal(err)
				}
			}
		})
	}
}
