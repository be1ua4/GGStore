"""Offline synthetic Apple SRP vectors using independent Python integer math.

No account/network/file input. Variable-time math is for fixtures only.
"""
import hashlib
import json
from pathlib import Path

N = int('''AC6BDB41324A9A9BF166DE5E1389582FAF72B6651987EE07FC3192943DB56050A37329CBB4A099ED8193E0757767A13DD52312AB4B03310DCD7F48A9DA04FD50E8083969EDB767B0CF6095179A163AB3661A05FBD5FAAAE82918A9962F0B93B855F97993EC975EEAA80D740ADBF4FF747359D041D5C33EA71D281E446B14773BCA97B43A23FB801676BD207A436C6481F1D2B9078717461A5B9D32E688F87748544523B524B0D57D5EA77A2775D2ECFA032CFBDBF52FB3786160279004E57AE6AF874E7303CE53299CCC041C7BC308D82A5698F3A8D0C38271AE35F8E9DBFBB694B5C803D89F7AE435DE236D525F54759B65E372FCD68EF20FA7111F9E4AFF73''', 16)
def encode(n):
    return n.to_bytes((n.bit_length() + 7) // 8, 'big')
def digest(*values):
    return hashlib.sha256(b''.join(values)).digest()

username = 'fixture@example.com'
salt = b'synthetic-salt-01'
vectors = []
for name, scheme, short_a, short_b, short_s in [
    ('s2k', 's2k', False, False, False),
    ('s2k-fo-short-A', 's2k_fo', True, False, False),
    ('short-B', 's2k', False, True, False),
    ('short-S', 's2k', False, False, True),
]:
    password = 'synthetic-password-never-a-real-account'
    p0 = digest(password.encode())
    p = hashlib.pbkdf2_hmac('sha256', p0.hex().encode() if scheme == 's2k_fo' else p0, salt, 17)
    a = 1 if short_a else int.from_bytes(digest(b'client ephemeral'), 'big')
    A = pow(2, a, N)
    gpad = (2).to_bytes(256, 'big')
    k = int.from_bytes(digest(encode(N), gpad), 'big')
    x = int.from_bytes(digest(salt, digest(b':' + p)), 'big')
    v = pow(2, x, N)
    for counter in range(5000):
        b = int.from_bytes(digest(b'server ephemeral', str(counter).encode()), 'big')
        B = (k*v + pow(2, b, N)) % N
        if short_b and len(encode(B)) == 256:
            continue
        u = int.from_bytes(digest(encode(A), encode(B)), 'big')
        S = pow((A * pow(v, u, N)) % N, b, N)  # server equation
        if short_s and len(encode(S)) == 256:
            continue
        assert S == pow((B-k*pow(2, x, N)) % N, a+u*x, N)  # client equation
        K = digest(encode(S))
        xor = bytes(l ^ r for l, r in zip(digest(encode(N)), digest(gpad)))
        M1 = digest(xor, digest(username.encode()), salt, encode(A), encode(B), K)
        M2 = digest(encode(A), M1, K)
        vectors.append(dict(name=name, username=username, password=password, scheme=scheme,
                            iterations=17, a=a.to_bytes(32, 'big').hex(),
                            salt=salt.hex(), p=p.hex(), A=encode(A).hex(), B=encode(B).hex(),
                            S=encode(S).hex(), K=K.hex(), M1=M1.hex(), M2=M2.hex()))
        break
    else:
        raise RuntimeError('No short encoding fixture found')
target = Path(__file__).resolve().parents[1] / 'backend/ipatool/internal/storeauth/testdata/gsa-srp.json'
target.parent.mkdir(exist_ok=True)
target.write_text(json.dumps(vectors, indent=2) + '\n', encoding='utf-8')
print('Generated four synthetic SRP vectors; client/server equations agree.')
