# Components and provenance

GG IPA is an independent project. It is not affiliated with Apple or iMazing.

* **GG IPA Engine 0.4**, source-built modification of
  https://github.com/majd/ipatool, MIT upstream notices retained.
  Base commit: `3e84853e2e5d60540a5022b64895d496910144eb`.
  Complete modified source: `backend/ipatool`; changes: `backend/README.md`.
  Current source/compiler/output hashes: `upstream/engine-integrity.json`.
  The original upstream EXE is **not included** in the current portable build.
* **filippo.io/bigmod v0.1.0**, https://github.com/FiloSottile/bigmod,
  BSD-3-Clause, used for constant-time modular arithmetic in the SRP delivery
  session. License: `licenses/bigmod-BSD-3-Clause.txt`. Protocol references and
  unverified compatibility assumptions: `AUTHENTICATION_AUDIT.md`.
* **pymobiledevice3 11.67.2**, https://github.com/doronz88/pymobiledevice3,
  GPL-3.0. Used for usbmux, pairing and installation proxy. Versioned source:
  https://pypi.org/project/pymobiledevice3/11.67.2/#files.
* **PySide6 Essentials / Qt 6.12.0**, https://www.qt.io/qt-for-python,
  LGPL-3.0/GPL-3.0/commercial (module dependent). The application dynamically
  loads the Qt libraries, which can be replaced in the portable distribution.
* **pywinpty 3.0.2**, https://github.com/andfoy/pywinpty, MIT.
* **PyInstaller 6.22.3**, https://pyinstaller.org, GPL-2.0 with bootloader exception.

Compatible Windows wheel hashes are pinned in `requirements-hashed.txt`.
Their distributed license files are in `licenses/`.
The initial portable build is intended for local evaluation. Preserve notices,
source availability and all applicable license obligations before redistribution.

## Credentials and local data

The UI sends passwords and 2FA via a Windows
pseudoterminal. Secrets are not included in process arguments, settings or
application log files. They necessarily exist temporarily in process memory;
Python and Go do not guarantee secure erasure of all copies. No telemetry or
hosted application backend is used. Network behavior still includes upstream
components, native runtime and Apple framework code; this has not been fully audited.

Version 0.3 replaces upstream credential persistence with current-user Windows
DPAPI. It persists session tokens, cookies and provisioning state, not the Apple
password. Password fields are excluded from JSON and filtered again at the
storage boundary. Expired tokens require explicit sign-in. Logout deletes the
complete local session file, including cookies/provisioning state; it does not
revoke Apple's server sessions or erase data from old application versions.
DPAPI does not protect against malware running as the same user, administrators
or a compromised operating system. There is no migration from upstream sessions.

Credential-free preparation downloads selected Apple framework data from Apple
and a pinned Unicorn native runtime from its upstream GitHub release. Apple data
is fetched locally per user and is not redistributed in our portable build.
Native runtime hashes and Apple file hashes are checked by the engine. These
checks do not establish that the underlying native code is free of vulnerabilities.

IPAs can contain account-related purchase metadata. Keep your library private.
An Apple account entitlement and a downloaded IPA do not guarantee successful
installation or launch on every iPhone. The implementation does not decrypt,
resign, bypass FairPlay or bypass device authorization.
