package storeauth

import (
	"bytes"
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"os"
	"testing"
)

func unhex(t *testing.T, text string) []byte {
	t.Helper()
	b, e := hex.DecodeString(text)
	if e != nil {
		t.Fatal(e)
	}
	return b
}
func TestAppleSRPIndependentPythonVectors(t *testing.T) {
	data, e := os.ReadFile("testdata/gsa-srp.json")
	if e != nil {
		t.Fatal(e)
	}
	// Decode public/private fields separately because JSON keys are case sensitive.
	var raw []map[string]json.RawMessage
	if e = json.Unmarshal(data, &raw); e != nil {
		t.Fatal(e)
	}
	for _, r := range raw {
		var v struct {
			Name, Username, Password, Scheme, S, K, M1, M2, P, Salt string
			Iterations                                              int
		}
		blob, _ := json.Marshal(r)
		_ = json.Unmarshal(blob, &v)
		var a, A, B string
		_ = json.Unmarshal(r["a"], &a)
		_ = json.Unmarshal(r["A"], &A)
		_ = json.Unmarshal(r["B"], &B)
		t.Run(v.Name, func(t *testing.T) {
			s := &gsaSRP{}
			copy(s.a[:], unhex(t, a))
			s.makePublic()
			defer s.close()
			if !bytes.Equal(s.A, unhex(t, A)) {
				t.Fatal("public ephemeral differs")
			}
			p, e := passwordKey(v.Password, unhex(t, v.Salt), v.Iterations, v.Scheme)
			if e != nil || !bytes.Equal(p, unhex(t, v.P)) {
				t.Fatal("password derivation differs")
			}
			proof, e := s.finish(v.Username, p, unhex(t, v.Salt), unhex(t, B))
			if e != nil {
				t.Fatal(e)
			}
			if !bytes.Equal(proof, unhex(t, v.M1)) || !bytes.Equal(s.key, unhex(t, v.K)) {
				t.Fatal("client proof/session key differs from independent server")
			}
			if s.verify(make([]byte, 32)) {
				t.Fatal("accepted invalid server proof")
			}
			if _, e = s.decrypt(make([]byte, 16)); e == nil {
				t.Fatal("decrypted before server verification")
			}
			if !s.verify(unhex(t, v.M2)) {
				t.Fatal("rejected valid server proof")
			}
			encrypted := encryptSyntheticSPD(s.key, []byte("synthetic session payload"))
			plain, e := s.decrypt(encrypted)
			if e != nil || string(plain) != "synthetic session payload" {
				t.Fatal("SPD decrypt failed")
			}
			encrypted[len(encrypted)-17] ^= 0xff
			if _, e = s.decrypt(encrypted); e == nil {
				t.Fatal("accepted invalid padding")
			}
		})
	}
}
func encryptSyntheticSPD(key, plain []byte) []byte {
	h := hmac.New(sha256.New, key)
	h.Write([]byte("extra data key:"))
	k := h.Sum(nil)
	h.Reset()
	h.Write([]byte("extra data iv:"))
	iv := h.Sum(nil)
	pad := 16 - len(plain)%16
	data := append(append([]byte(nil), plain...), bytes.Repeat([]byte{byte(pad)}, pad)...)
	block, _ := aes.NewCipher(k)
	cipher.NewCBCEncrypter(block, iv[:16]).CryptBlocks(data, data)
	return data
}
func TestSRPExponentCarryAndInvalidParameters(t *testing.T) {
	for i := 0; i < 20; i++ {
		a := sha([]byte{byte(i), 1})
		u := sha([]byte{byte(i), 2})
		x := sha([]byte{byte(i), 3})
		if i == 0 {
			a = bytes.Repeat([]byte{255}, 32)
			u = bytes.Clone(a)
			x = bytes.Clone(a)
		}
		expected := new(big.Int).Mul(new(big.Int).SetBytes(u), new(big.Int).SetBytes(x))
		expected.Add(expected, new(big.Int).SetBytes(a))
		if new(big.Int).SetBytes(srpExponent(a, u, x)).Cmp(expected) != 0 {
			t.Fatal("exponent carry error")
		}
	}
	for _, B := range [][]byte{nil, {0}, bytes.Repeat([]byte{255}, 256), unhex(t, srpNHex)} {
		s, _ := newGSASRP()
		if _, e := s.finish("fixture", make([]byte, 32), make([]byte, 16), B); e == nil {
			t.Fatal("accepted invalid server public value")
		}
		s.close()
	}
	for _, i := range []int{-1, 0, 2_000_001} {
		if _, e := passwordKey("fixture", make([]byte, 16), i, "s2k"); e == nil {
			t.Fatal("accepted unbounded KDF")
		}
	}
	if _, e := passwordKey("fixture", make([]byte, 16), 1, "unknown"); e == nil {
		t.Fatal("accepted unknown KDF")
	}
}
