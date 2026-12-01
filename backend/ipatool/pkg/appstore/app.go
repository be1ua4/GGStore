package appstore

import (
	"encoding/json"
	"time"

	"github.com/rs/zerolog"
)

type App struct {
	PriceKnown   bool       `json:"-"`
	Seller       string     `json:"sellerName,omitempty"`
	Currency     string     `json:"currency,omitempty"`
	ArtworkURL   string     `json:"artworkUrl100,omitempty"`
	ID           int64      `json:"trackId,omitempty"`
	BundleID     string     `json:"bundleId,omitempty"`
	Name         string     `json:"trackName,omitempty"`
	Version      string     `json:"version,omitempty"`
	Price        float64    `json:"price,omitempty"`
	PurchaseDate time.Time  `json:"purchaseDate,omitzero"`
	Platforms    []Platform `json:"platforms,omitzero"`
}

func (a *App) UnmarshalJSON(data []byte) error {
	type plain App
	var value struct {
		*plain
		Price *float64 `json:"price"`
	}
	value.plain = (*plain)(a)
	if err := json.Unmarshal(data, &value); err != nil {
		return err
	}
	a.PriceKnown = value.Price != nil
	if value.Price != nil {
		a.Price = *value.Price
	}
	return nil
}

type VersionHistoryInfo struct {
	App                App
	LatestVersion      string
	VersionIdentifiers []string
}

type VersionDetails struct {
	VersionID     string
	VersionString string
	Success       bool
	Error         string
}

type Apps []App

func (apps Apps) MarshalZerologArray(a *zerolog.Array) {
	for _, app := range apps {
		a.Object(app)
	}
}

func (a App) MarshalZerologObject(event *zerolog.Event) {
	event.
		Int64("id", a.ID).
		Str("bundleID", a.BundleID).
		Str("name", a.Name).
		Str("version", a.Version).
		Float64("price", a.Price)

	if !a.PurchaseDate.IsZero() {
		event.Time("purchaseDate", a.PurchaseDate)
	}

	if a.Platforms != nil {
		platforms := make([]string, len(a.Platforms))
		for index, platform := range a.Platforms {
			platforms[index] = string(platform)
		}

		event.Strs("platforms", platforms)
	}
}
