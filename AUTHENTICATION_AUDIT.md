# Targeted authentication review — 2026-12-01

This is a limited review, not an independent security audit or assurance that
all data flows are safe. No real password, 2FA code, token, cookie, process
memory or TLS payload was collected in this review.

## 0.4 delivery implementation and its verification limits

0.4.1 correction: a user received a code while the dispatch response failed
validation. Version 0.4 incorrectly hid/disabled code entry unless its dispatch
acknowledgement was accepted. Code entry is now available in method, phone and
code states, including during resend cooldown. Manual code submission does not
claim successful dispatch and still requires a genuine Store login reply.
It performs no automatic resend. Regression tests cover this exact scenario
and a code delivered during SRP setup before an explicit send action.

The private 0.4 build adds a separate GrandSlam SRP session before exposing
delivery actions. It verifies the server's M2 before decrypting session data.
The explicit actions are trusted-device delivery, discovery of trusted phone
IDs, SMS to a selected ID, resend, code entry, method change and cancel.
Requests use HTTPS `gsa.apple.com`, with no redirects and bounded responses.
No hosted anisette service or application telemetry is introduced.

The protocol is not a public supported Apple API. Compatibility identities and
request shapes follow public protocol implementations/research, rather than
an Apple integration contract. References:

* https://github.com/SideStore/apple-private-apis/blob/master/icloud-auth/src/client.rs
* https://github.com/SideStore/AltSign/blob/develop/Sources/ALTAppleAPI%2BAuthentication.swift
* https://github.com/parawanderer/OpenTagViewer/blob/main/docs/findmy-export/01-authentication.md

The UI reports an accepted *request*, never confirmed delivery. It exposes only
masked phone labels. IDs come from Apple's reply; ID 1 is never assumed.
Discovery HTTP 201 is treated as a possible SMS side effect. Only an unambiguous
single number is associated with that send, and no duplicate send is automatic.
Attempted sends have a cooldown even if a response is lost. Code submission is
limited to three explicit attempts per flow. Changing methods does not send.

The obtained code is submitted directly to the App Store login operation. It
is not first consumed by a GSA verification operation, and GSA success/PET is
never presented as a Store download session. A real Store account/token reply
is required. **Acceptance of this GSA-requested code by the Store flow remains
unverified against live Apple accounts.** This is a material compatibility risk,
not evidence of a complete working public login solution.

Offline verification covers independent Python integer/server SRP vectors
(including short A/B/S encodings), both password KDF schemes, synthetic server
proof tampering, SPD decrypt/padding, HTTP rejection/redirect/rate limits,
selected phone IDs, 201 duplicate prevention, GUI actions and the actual Go
masked terminal reader. These tests use no real Apple account or real codes.
Independent cryptographic review, live end-to-end testing and account-method
coverage are still required. Security keys and other unknown challenges fail
with an unsupported-method error rather than an invented successful send.

## Historical functional gap in 0.3: ambiguous verification response

The upstream compatibility layer maps a response with empty `failureType` and
`customerMessage == MZFinance.BadLogin.Configurator_message` to
`ErrAuthCodeRequired` when no verification code was supplied. Our CLI then
asks for a 2FA code. This is a compatibility heuristic, not evidence that Apple
accepted the password, delivered a push, or sent an SMS.

The original dialog was too definite. Version 0.3 did not implement dispatch
or resend. Version 0.4 adds the separate flow above; it has not been tested
using the user's main account.

Before a production release, verify delivery and actual Store acceptance on
disposable accounts. A code from an unrelated browser session must not be
assumed to work in this app.

## Windowed terminal startup regression

The first 0.4 frozen self-check failed before contacting Apple: winpty-rs 1.0.4
unwrapped the ShowWindow return indicating an already-hidden console as an
error. This produced a pyo3 PanicException with HRESULT 0x800700BB under hidden
startup. The wrapper now prepares and hides only a console it allocated itself,
does not interpret ShowWindow's visibility return as an error, and converts this
specific native panic at the spawn boundary to a fixed public error.
It does not hide an existing caller console. The hidden pythonw self-check
successfully started the real engine and GUI after this change.

## What live observation can establish

`tools/watch_network.ps1` records only established TCP connection snapshots for
the two named application processes. It never reads command lines, environment,
memory, request/response data or session files. Reports go to the git-ignored
`diagnostics/` directory. They are local and are not uploaded automatically.

The observer can show remote IP/port and first/last observation times. It cannot
show which data an HTTPS connection carried, prove ownership of every endpoint,
detect all short-lived/UDP connections, or block a transfer. Loopback sockets
are used by the local pseudoterminal adapter; seeing them is not, by itself,
evidence of an external connection.

## Remaining security gaps

* The domain checks are application-level controls; there is no independent
  Windows firewall/WFP egress policy covering every native dependency.
* Native runtime downloads use pinned hashes, but their HTTP client can follow
  redirects using Go defaults. Artifact integrity checks and TLS do not replace
  an independent all-process network policy or a native-code audit.
* Safe persistent runtime event logging has not been added to the application.
  The existing raw pseudoterminal buffer is not written to a log file. It can
  contain personal information in memory and must not be dumped for debugging.
* A future runtime journal should construct records from an allowlist of event
  fields: build ID, operation/stage enum, allowed destination hostname, counts,
  duration and a fixed error code. It must not log raw URLs/query strings,
  headers, Apple IDs, passwords, codes, cookies or tokens. Logging is detection
  evidence, not prevention; retention/access controls must be specified.
* Live sign-in/download/install and a full independent audit are still pending.

## Timing

Our earlier credential-free first preparation completed in about 132 seconds;
this is an observation from one test, not a time bound for every network.
The UI reports bytes already received, not a known download percentage. The
backend preparation context has a ten-minute limit; the wrapper also has an
idle timeout. Successful later preparation reuses validated cache files.
