package appstore

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"strings"
)

var ErrRedownloadUnavailable = errors.New("Apple did not provide an entitled download")

// ResolveOwnedApp checks an authenticated redownload response, not the public
// catalog. It never acquires a license, transfers an IPA or returns signed URLs.
func (t *appstore) ResolveOwnedApp(ctx context.Context, account Account, id int64) (App, error) {
	if id <= 0 {
		return App{}, ErrAppNotFound
	}
	mac, err := t.machine.MacAddress()
	if err != nil {
		return App{}, err
	}
	guid := strings.ReplaceAll(strings.ToUpper(mac), ":", "")
	response, _, err := t.sendDownloadProduct(ctx, account, App{ID: id}, guid, "", PlatformIPhone)
	data := normalizeDownloadFailure(response.Data)
	switch data.FailureType {
	case FailureTypeLicenseNotFound:
		return App{}, ErrLicenseRequired
	case FailureTypePasswordTokenExpired, FailureTypeSignInRequired, FailureTypeDeviceVerificationFailed:
		return App{}, ErrPasswordTokenExpired
	}
	if err != nil {
		return App{}, err
	}
	if response.StatusCode != 200 || data.FailureType != "" || len(data.Items) != 1 || data.Items[0].URL == "" {
		return App{}, ErrRedownloadUnavailable
	}
	return ownedAppFromDownloadMetadata(id, data.Items[0])
}

func ownedAppFromDownloadMetadata(id int64, item downloadItemResult) (App, error) {
	actual, err := strconv.ParseInt(fmt.Sprint(item.Metadata["itemId"]), 10, 64)
	if err != nil || actual != id {
		return App{}, ErrRedownloadUnavailable
	}
	text := func(key string) string { value, _ := item.Metadata[key].(string); return strings.TrimSpace(value) }
	name, bundle, version := text("itemName"), text("softwareVersionBundleId"), text("bundleShortVersionString")
	if name == "" || len(name) > 512 || bundle == "" || len(bundle) > 255 || len(version) > 128 {
		return App{}, ErrRedownloadUnavailable
	}
	return App{ID: id, Name: name, BundleID: bundle, Version: version, ArtworkURL: item.ArtworkURL, Platforms: []Platform{PlatformIPhone}}, nil
}
