package storeauth

import (
	"context"
	"encoding/json"
	"github.com/majd/ipatool/v2/internal/sap/assets"
	"github.com/majd/ipatool/v2/internal/sap/machine"
	"net/http"
)

// FreshGSAHeaders refreshes OTP from a GSA-only in-memory provisioning database.
// It must never overwrite the separate App Store provisioning database.
func FreshGSAHeaders(ctx context.Context, encoded []byte) (http.Header, []byte, error) {
	state, err := decodeAnisetteState(encoded)
	if err != nil || len(state.Provisioning) == 0 {
		return nil, nil, ErrGSAProtocol
	}
	bundle, err := assets.Load(ctx)
	if err != nil {
		return nil, nil, err
	}
	adi, err := machine.OpenModernADI(ctx, bundle, state.Identifier, state.Provisioning)
	if err != nil {
		return nil, nil, err
	}
	defer adi.Close()
	mid, otp, err := adi.RequestOTP(machineDSID)
	if err != nil {
		return nil, nil, err
	}
	state.Provisioning, err = adi.State()
	if err != nil {
		return nil, nil, err
	}
	updated, err := json.Marshal(state)
	if err != nil {
		return nil, nil, ErrGSAProtocol
	}
	return anisetteHeaders(state, otp, mid), updated, nil
}
