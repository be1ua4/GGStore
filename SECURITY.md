# Security status — private alpha 0.15 — 2026-12-01

**Release status: NOT READY FOR PUBLIC DISTRIBUTION.**

Current scoped review and unresolved release blockers are recorded in
[SOURCE_AUDIT_015.md](SOURCE_AUDIT_015.md). Update delivery and signing are
described in [UPDATE_DESIGN.md](UPDATE_DESIGN.md). These are a first-party
source review and tests, not an independent penetration test or certification.

0.15 streams USB transfer in 4 MiB chunks with byte progress, limits runtime
artifact requests/redirects to explicit HTTPS hosts, rejects nonstandard HTTPS
ports on authenticated Apple requests, validates IPA plist roots/bundle IDs,
avoids restarting icon requests on sorting, bounds interactive prompt scanning,
and removes arbitrary USB exception text from public errors.
Backend commands now also exclude parallel operations with a per-Windows-user
mutex and compare the selected account's fingerprint with the in-process session
before Store operations. No raw email or token is placed in that scope argument.

The update button checks Ed25519-signed release metadata in a separate,
cookie-free Qt client. It does not automatically download, verify package
bytes, install or replace the application. No release was published here.
The local encrypted release key is excluded from Git and packaged files.
Unsigned Windows binaries and native-code review remain public-release blockers.

The sections below preserve historical evidence; they must not be interpreted
as new independent live tests of the current version.

0.6 changes the GUI to a single owned-app selection/install flow. Private cache
paths are scoped to a normalized account hash; the current account and package
bundle identity are checked before installation. The chosen USB identifier is
snapshotted and never silently replaced by another device. Cancellation is
honored before device transfer; active installation is not forcibly interrupted.
The source is tested with synthetic installers; user-reported Google Translate
installation/launch applies to the earlier UI, not a new independent 0.6 test.

The optional missing-app resolver requests authenticated redownload metadata,
not a purchase/acquisition. Only a response for the matching item ID with a
package URL, name and bundle ID is accepted. Signed package URLs/tokens are not
returned to the GUI or stored in the recovered app record. Verified metadata is
saved in DPAPI under the authenticated account's DSID and merged into its full
history. This is not a guarantee of complete history, future availability, safe
banking functionality or package launch; the actual download rechecks Apple.

0.5 adds all-purchases output and async public artwork lookup. Artwork uses a
separate Qt HTTP client without Apple Account cookies/headers, HTTPS Apple
catalog/CDN hosts only, no redirects, 12-second requests, bounded responses,
bounded raster decoding and an in-memory cache. Bulk lookup sends public app
IDs in batches of 50; this still discloses those lookup IDs to Apple. A missing
icon does not change purchase names or make a listing disappear. These native
Qt/network/image paths still require independent review before public release.

## Current 0.4 changes and evidence

Version 0.4 adds explicit device/SMS code requests with SRP server proof
verification, masked phone selection, resend cooldown and bounded manual code
attempts. Offline synthetic tests pass; live delivery and Store acceptance have
not been established. This is a private experimental authentication flow,
not universal Apple Account support. See `AUTHENTICATION_AUDIT.md` for protocol
assumptions, test scope and the remaining cross-flow compatibility risk.

The current engine is source-built from `backend/ipatool`, using our narrow
Windows entry point (`cmd/gg`, build tag `ggengine`). It does not ship the
downloaded upstream EXE or use its legacy password/keyring CLI. The historical
review below concerns versions 0.1/0.2 and must not be read as a finding that
the new build still has the same dependency versions or password persistence.

* Apple passwords are excluded from Account JSON on both encode and decode,
  and filtered again at the storage boundary. They still exist in memory during
  sign-in; complete erasure of every Go/Python string copy is not guaranteed.
* Tokens, cookies and provisioning state use Windows current-user DPAPI.
  No plaintext cookie file or separate ipatool passphrase is used. Logout removes
  the complete local session file, even if it is damaged. Old sessions are not
  imported or deleted. Server-side Apple session revocation is not implemented.
* Credential-free preparation successfully fetched/verified Apple framework
  components and verified/loaded the native runtime in a separate test profile.
  Authentication requires the component caches and does not download them while
  holding a password. New progress events contain only stage/count/byte fields.
* Compiler upgraded to Go 1.27.4. Selected vulnerable modules were upgraded.
  `upstream/engine-advisory-report.json` records the exact current EXE and package
  inventory checked with OSV. No matches were returned in the latest check.
  This is a known-advisory check, not an absence-of-vulnerabilities claim.
* Offline engine compilation verifies module hashes and compares two builds.
  `upstream/engine-integrity.json` records the complete source inventory and
  compiler/output hashes. The compiler EXE is compared to the pinned official
  Go archive. This is same-machine repeatability, not independent attestation.
* Python wheels are locked by SHA-256 and installed into an isolated build
  environment with source distributions disabled. The builder checks that
  advisory results correspond to the current engine and installed versions.
* Asset HTTP requests have timeouts, an exact host list and bounded redirects.
  Package downloads require HTTPS Apple-family hosts. Native dependent DLLs are
  loaded from the verified library directory/System32. These controls have tests.
* The actual Go password/2FA reader was exercised through a real Windows
  pseudoterminal with synthetic credentials; neither secret appeared in output.

## Remaining release blockers

* A full independent review of authentication, storage and third-party/native
  dependencies has not been completed. Qt/CPython/Unicorn native security is not
  cleared by scanning Python package names and Go metadata.
* No fresh disposable-account sign-in/2FA, real owned IPA download or physical
  iPhone installation has been verified for 0.4. The new SRP/protocol code needs
  independent cryptographic review and live compatibility tests.
* Executable/installer signing, signed updates, independent build attestation,
  a vulnerability response process and release/source-license review remain.
* DPAPI cannot defend against same-user malware, an administrator or a compromised
  OS. Malicious trusted roots, memory inspection and local cache replacement by
  the same user are outside the current protection boundary. No 100% guarantee.

The private build is suitable for further review and disposable-account testing;
it must not be marketed as audited/certified or publicly released as production.

## Historical review of 0.1/0.2

This is a limited source and dependency review, not a penetration test,
complete audit, malware certification or guarantee of account safety.
No real credentials were requested, read from disk, extracted from processes,
or used during this review. A user had independently attempted a login.

## Evidence and scope

* Backend: upstream `majd/ipatool` tag v2.8.1,
  commit `3e84853e2e5d60540a5022b64895d496910144eb`.
* SHA-256 of archive and Windows executable: `upstream/integrity.json`.
  Correspondence with the publisher's release does not establish safety.
* Read relevant sections of login, endpoint validation, credential persistence,
  terminal input, Apple asset download and runtime loading. This is not a review
  of every line of ipatool or its transitive/native dependencies.
* `tools/check_advisories.py` queried OSV using installed Python package versions
  and module versions extracted from the **actual pinned EXE's** Go build info.
  Report: `upstream/advisory-report.json`. The API receives public package
  names and versions only. It receives no account data.
* Network observation of the running backend showed connections to Apple IP
  addresses. A separate one-byte range request to the pinned Apple asset URL
  succeeded. This is not a complete traffic capture and proves neither where
  every earlier request went nor that the binary matches reviewed source.

## Findings and release requirements

### Credential persistence — release decision required

`pkg/appstore/appstore_login.go` populates `Account.Password` and serializes
the entire account to the ipatool keychain. `cmd/common.go` selects the encrypted
file backend on Windows. The separate keychain passphrase is meaningful
protection, but the account password is still stored by a component we ship.
Cookies and other session state are also persisted by upstream.

The original UI wording that the application does not save entered secrets was
incomplete: the wrapper does not, but its backend does. Version 0.2 discloses
this on the login screen. Production should minimize persistent credentials,
prefer tokens/session-only authentication where technically supported, use
Windows-protected storage when persistence is needed, and document exactly
what logout removes. Removing the saved password requires handling token
expiry through reauthentication instead of silently breaking refresh.

### Known-advisory version matches — release blocked pending assessment

OSV checked 180 Python/Go entries and returned matches for four Go components:

| Component in EXE | Version | Example advisory |
| --- | --- | --- |
| github.com/andybalholm/brotli | v1.2.1 | GO-2026-6888: excessive memory allocation on crafted input |
| github.com/klauspost/compress | v1.18.7 | GO-2026-6865: panic on crafted frames |
| golang.org/x/net | v0.58.0 | Multiple matches, see JSON report |
| Go standard library | go1.26.5 | Multiple matches, see JSON report |

A match is **not proof that an exploitable path exists in GG IPA**. Some
records concern HTTP servers; this app is a client. Each result needs function
reachability/usage assessment, upgrading when appropriate and a source rebuild.
No RCE or credential theft is claimed to have been demonstrated.

No OSV matches were returned for the installed Python package entries in this
run. That does not clear Qt native components, Python itself, runtime downloads,
unknown vulnerabilities or malicious packages.

References:

* https://api.osv.dev/v1/vulns/GO-2026-6888
* https://api.osv.dev/v1/vulns/GO-2026-6865
* https://api.osv.dev/v1/vulns/GO-2026-6603
* https://api.osv.dev/v1/vulns/GO-2026-5942

### Source-to-binary provenance — not established independently

The downloaded executable reports Go 1.26.5, the expected source revision and
`vcs.modified=true` / module `v2.8.1+dirty`. This flag is not evidence of malware;
its cause has not been established here. We have not reproduced the build or
validated a signed attestation linking the complete build input to the EXE.
There is a plausible benign explanation: the release workflow builds Windows
arm64 before amd64 into the same source directory, and its `.gitignore` does
not exclude the resulting EXE. An earlier untracked build output can mark the
next build dirty. This observation is an inference, not reproduced proof.

Before public release, build from an explicitly reviewed source tree in CI,
record the patch set and compiler/dependency inventory, minimize build secrets,
pin CI actions, generate an SBOM/provenance record and sign the deliverables.

### Runtime downloads and native execution — separate review required

Upstream retrieves selected Apple framework data from an Apple restore image,
verifies expected file digests and downloads a Unicorn native runtime from an
upstream release with pinned archive and library hashes. The native runtime is
loaded into the backend process. The presence of hashes is good integrity
checking, not a substitute for reviewing the runtime, loader search paths,
cache ACLs and third-party supply chain.

Authenticated Store URLs are constrained to HTTPS Apple hosts in the reviewed
code. Package/artwork downloads have a broader host/scheme policy. Review
redirect handling and the distinction between credential-bearing requests and
unauthenticated asset requests with an instrumented disposable test account.

### Login waiting — wrapper corrected, underlying request not pinpointed

Original wrapper allowed up to 30 minutes with no useful status. Some upstream
asset clients use `http.Client{}` with no explicit request timeout and login
uses a background context. That is a plausible contributor to the observed
wait, but the exact blocked request was not captured.

Wrapper 0.2 now shows elapsed time, stops silent login after 120 seconds and
caps active login time at five minutes. Time spent in user input dialogs is
excluded. This is a containment/diagnostic change; successful Apple login is
still unverified. Production needs credential-free component preparation,
per-request timeouts, safe stage diagnostics and bounded retries in the backend.

### GUI and distribution hardening

Dynamic labels and backend error dialogs now explicitly use plain text to
avoid interpreting app metadata / error strings as rich text. These changes do
not establish that an exploit existed in the prior wrapper.

The build is unsigned. Dependency versions are recorded but the installation
pipeline does not yet enforce a full artifact hash lock for Python packages.
Public distribution also needs source/license compliance review, signed update
manifests, a disclosure/contact process, an explicit privacy policy based on
verified behavior, and tests on supported Windows/iOS versions.

## Current recommendation

Do not use the current build with a primary Apple Account or advertise it as
audited, certified or safe for public distribution. Use a disposable test
environment and an account intended for testing after resolving the findings.
Successful functional tests are not security assurance.

No account compromise has been established by this review. If the user observes
unrecognized account activity, follow Apple's account security guidance:
https://support.apple.com/en-us/102560.
