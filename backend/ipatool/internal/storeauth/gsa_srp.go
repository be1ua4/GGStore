package storeauth

// GrandSlam's SRP-6a encoding differs from RFC 5054 (minimal A/B/S encoding,
// username omitted only from x). Modular exponentiation uses filippo.io/bigmod;
// do not replace it with a variable-time math/big exponentiation for secrets.
import (
	"bytes"
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"errors"

	"filippo.io/bigmod"
)

const srpNHex = "AC6BDB41324A9A9BF166DE5E1389582FAF72B6651987EE07FC3192943DB56050A37329CBB4A099ED8193E0757767A13DD52312AB4B03310DCD7F48A9DA04FD50E8083969EDB767B0CF6095179A163AB3661A05FBD5FAAAE82918A9962F0B93B855F97993EC975EEAA80D740ADBF4FF747359D041D5C33EA71D281E446B14773BCA97B43A23FB801676BD207A436C6481F1D2B9078717461A5B9D32E688F87748544523B524B0D57D5EA77A2775D2ECFA032CFBDBF52FB3786160279004E57AE6AF874E7303CE53299CCC041C7BC308D82A5698F3A8D0C38271AE35F8E9DBFBB694B5C803D89F7AE435DE236D525F54759B65E372FCD68EF20FA7111F9E4AFF73"

type gsaSRP struct {
	a                          [32]byte
	A, key, proof, serverProof []byte
	verified                   bool
}

func srpModulus() ([]byte, *bigmod.Modulus) {
	n, _ := hex.DecodeString(srpNHex)
	m, err := bigmod.NewModulus(n)
	if err != nil {
		panic("invalid fixed SRP group")
	}
	return n, m
}
func minimal(b []byte) []byte { return bytes.TrimLeft(b, "\x00") }
func sha(parts ...[]byte) []byte {
	h := sha256.New()
	for _, p := range parts {
		h.Write(p)
	}
	return h.Sum(nil)
}
func newGSASRP() (*gsaSRP, error) {
	s := &gsaSRP{}
	if _, err := rand.Read(s.a[:]); err != nil {
		return nil, err
	}
	s.makePublic()
	return s, nil
}
func (s *gsaSRP) makePublic() {
	_, m := srpModulus()
	g, _ := bigmod.NewNat().SetBytes([]byte{2}, m)
	s.A = append([]byte(nil), minimal(bigmod.NewNat().Exp(g, s.a[:], m).Bytes(m))...)
}
func passwordKey(password string, salt []byte, iterations int, scheme string) ([]byte, error) {
	if iterations < 1 || iterations > 2_000_000 || len(salt) < 8 || len(salt) > 64 {
		return nil, ErrGSAProtocol
	}
	p := sha([]byte(password))
	defer clear(p)
	switch scheme {
	case "", "s2k":
	case "s2k_fo":
		p = hex.AppendEncode(nil, p)
		defer clear(p)
	default:
		return nil, ErrGSAUnsupported
	}
	return pbkdf2.Key(sha256.New, string(p), salt, iterations, 32)
}

// Fixed-width schoolbook multiplication/addition for exponent a + u*x.
func srpExponent(a, u, x []byte) []byte {
	out := make([]byte, 64)
	for i := 31; i >= 0; i-- {
		var carry uint32
		for j := 31; j >= 0; j-- {
			k := i + j + 1
			v := uint32(out[k]) + uint32(u[i])*uint32(x[j]) + carry
			out[k] = byte(v)
			carry = v >> 8
		}
		out[i] = byte(carry)
	}
	var carry uint32
	for k := 63; k >= 0; k-- {
		var av uint32
		if k >= 32 {
			av = uint32(a[k-32])
		}
		v := uint32(out[k]) + av + carry
		out[k] = byte(v)
		carry = v >> 8
	}
	return out
}
func (s *gsaSRP) finish(username string, p, salt, B []byte) ([]byte, error) {
	n, m := srpModulus()
	B = minimal(B)
	if len(B) == 0 || len(B) > 256 || len(p) != 32 {
		return nil, ErrGSAProtocol
	}
	b, err := bigmod.NewNat().SetBytes(B, m)
	if err != nil || b.IsZero() == 1 {
		return nil, ErrGSAProtocol
	}
	g, _ := bigmod.NewNat().SetBytes([]byte{2}, m)
	x := sha(salt, sha([]byte(":"), p))
	defer clear(x)
	u := sha(s.A, B)
	defer clear(u)
	if bytes.Equal(u, make([]byte, 32)) {
		return nil, ErrGSAProtocol
	}
	gPad := make([]byte, 256)
	gPad[255] = 2
	kBytes := sha(n, gPad)
	k, _ := bigmod.NewNat().SetBytes(kBytes, m)
	gx := bigmod.NewNat().Exp(g, x, m)
	gx.Mul(k, m)
	b.Sub(gx, m)
	if b.IsZero() == 1 {
		return nil, ErrGSAProtocol
	}
	exponent := srpExponent(s.a[:], u, x)
	defer clear(exponent)
	shared := bigmod.NewNat().Exp(b, exponent, m).Bytes(m)
	defer clear(shared)
	s.key = sha(minimal(shared))
	hn, hg := sha(n), sha(gPad)
	for i := range hn {
		hn[i] ^= hg[i]
	}
	s.proof = sha(hn, sha([]byte(username)), salt, s.A, B, s.key)
	s.serverProof = sha(s.A, s.proof, s.key)
	return append([]byte(nil), s.proof...), nil
}
func (s *gsaSRP) verify(proof []byte) bool {
	s.verified = len(proof) == 32 && subtle.ConstantTimeCompare(proof, s.serverProof) == 1
	return s.verified
}
func (s *gsaSRP) decrypt(data []byte) ([]byte, error) {
	if !s.verified || len(data) == 0 || len(data) > 1<<20 || len(data)%aes.BlockSize != 0 {
		return nil, ErrGSAProtocol
	}
	derive := func(label string) []byte { h := hmac.New(sha256.New, s.key); h.Write([]byte(label)); return h.Sum(nil) }
	key, iv := derive("extra data key:"), derive("extra data iv:")
	defer clear(key)
	defer clear(iv)
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	plain := make([]byte, len(data))
	cipher.NewCBCDecrypter(block, iv[:16]).CryptBlocks(plain, data)
	pad := int(plain[len(plain)-1])
	if pad < 1 || pad > 16 || pad > len(plain) {
		clear(plain)
		return nil, errors.New("invalid GSA encrypted response")
	}
	bad := 0
	for i := 0; i < pad; i++ {
		bad |= int(plain[len(plain)-1-i] ^ byte(pad))
	}
	if bad != 0 {
		clear(plain)
		return nil, ErrGSAProtocol
	}
	return plain[:len(plain)-pad], nil
}
func (s *gsaSRP) close() {
	clear(s.a[:])
	clear(s.key)
	clear(s.proof)
	clear(s.serverProof)
	s.verified = false
}
