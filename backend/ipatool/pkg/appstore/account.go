package appstore

type Account struct {
	Email               string `json:"email,omitempty"`
	PasswordToken       string `json:"passwordToken,omitempty"`
	DirectoryServicesID string `json:"directoryServicesIdentifier,omitempty"`
	Name                string `json:"name,omitempty"`
	StoreFront          string `json:"storeFront,omitempty"`
	// GG IPA: a password may exist during login, but is never serialized or
	// restored. Expired tokens require an explicit new interactive login.
	Password string `json:"-"`
	Pod      string `json:"pod,omitempty"`
}
