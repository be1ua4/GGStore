# GG IPA Engine 0.4 (private alpha)

The engine is our Windows entry point and security modifications to the pinned
MIT-licensed `majd/ipatool` source, not a claim that we independently implemented
or audited Apple's protocols. The complete working source is `ipatool/`.
Original MIT copyright/license notices are retained. The overall GG IPA
application and our additions are distributed under the root GPL-3.0 license.

Build entry point: `cmd/gg`, build tag `ggengine`. The upstream Cobra/MCP CLI
and legacy OS keyring providers are excluded from this entry point/build.

Important changes:

* Explicit GrandSlam SRP-backed trusted-device/SMS delivery actions, trusted
  phone ID discovery, resend cooldown and at most three manual code attempts.
  Server M2 is checked before decrypting session data. Secret modular
  exponentiation uses `filippo.io/bigmod` rather than variable-time `math/big`.
  Independent Python/server synthetic vectors cover s2k/s2k_fo and short A/B/S.
  Store accepts the code via its own login call; cross-flow compatibility has
  not been established by live Apple testing. See `AUTHENTICATION_AUDIT.md`.

* Windows current-user DPAPI protects session tokens, cookies and provisioning
  state. No Apple account password is serialized/deserialized. A separate
  defensive storage filter strips `password` from account JSON.
* No automatic password-based refresh. Expired sessions require a fresh login.
* Preparation of Apple assets and native runtime is a separate command without
  credentials. Authentication is cache-only for these components.
* No migration or reading of another ipatool installation's account state.
* New CLI only exposes `prepare`, `auth login/info/revoke`, `search`,
  `list-purchases` and `download`; no license acquisition/purchase or MCP server.
* Fixed structured errors do not dump upstream response bodies, signed URLs,
  passwords or cookies. Preparation progress reports only stage/counts/bytes.
* Store downloads require HTTPS Apple-family hosts. Asset extraction additionally
  has an exact host list, bounded redirects and request/header timeouts.
* Windows runtime DLL loading searches only its verified library directory and
  System32 for dependent DLLs.
* Compiler and selected dependencies have been updated. Full version-specific
  advisory results are in `upstream/engine-advisory-report.json` at repository root.

## Build

Use the Go 1.27.4 Windows x64 archive pinned by official metadata in
`toolchains/go-download.json` (local toolchain directory is not checked in).
Download dependencies through Go's module proxy, with the checksum database
enabled, then run:

```powershell
./.venv/Scripts/python tools/build_engine.py
```

The build command disables network access through Go's module settings, verifies
cached modules against `go.sum`, compiles twice and compares executable SHA-256.
The resulting `upstream/engine-integrity.json` records source hashes and compiler
metadata. This comparison is reproducibility on one machine; it is not a
third-party source attestation. Do not edit the manifest by hand.

## Tests and unresolved scope

Windows DPAPI, cookie scoping/deletion, password serialization, safe errors and
host policy have dedicated tests. Upstream framework tests require the actual
verified Apple components and Unicorn runtime; they must not be reported as
passing if preparation or network access fails. Tests never need a real Apple
Account unless they explicitly exercise live sign-in/download.

DPAPI does not protect secrets from malware running as the same Windows user,
administrators or a compromised OS. Passwords still exist transiently in process
memory while signing in; Go/Python do not guarantee complete erasure of copies.
The executable/installer is not publisher-signed. An independent audit, native
runtime/Python/Qt supply-chain review and a real disposable-account download/USB
installation test remain necessary before public release.
