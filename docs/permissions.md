# macOS permissions and privacy

| Capability | Permission | Why | Where to enable |
|---|---|---|---|
| System audio (other participants) | **Screen & System Audio Recording** | ScreenCaptureKit is the supported API to capture system audio output | System Settings › Privacy & Security › Screen & System Audio Recording |
| Microphone (Draft Mode) | **Microphone** | Turning your spoken Russian into English | System Settings › Privacy & Security › Microphone |
| Global shortcuts | none | Carbon hot keys do not require Accessibility | — |

## Behavior

- `SystemAudioCapture.hasPermission()` uses `CGPreflightScreenCaptureAccess`; the app requests it
  with `CGRequestScreenCaptureAccess` (system prompt, once). If denied, capture start fails with
  `AudioCaptureError.permissionDenied` and the overlay shows instructions; nothing is retried
  silently and macOS protections are never bypassed.
- Microphone uses `AVCaptureDevice.requestAccess(for: .audio)`; the usage string lives in
  `apps/macos/Resources/Info.plist`.
- Permissions are attributed to the **responsible app**. Run the bundled app
  (`scripts/build_app.sh`) to test the real flow. Spikes launched from a terminal inherit the
  terminal's (or VS Code's) permission — grant it to that app for spike runs, and revoke afterwards.
- After granting Screen & System Audio Recording, macOS usually requires restarting the app.
- Grants are tied to the code signature. `scripts/build_app.sh` signs with an "Apple Development"
  certificate when one is in the keychain (or `TELEPROMPTER_SIGN_IDENTITY`), so grants survive
  rebuilds. An ad-hoc signature is a hash of one build: after every rebuild macOS asks again even
  though the old toggle still looks enabled. Fix a stale entry with
  `tccutil reset ScreenCapture dev.local.aiteleprompter`, relaunch and allow again.
- On recent macOS versions the system periodically asks the user to re-confirm screen/audio
  recording access for apps; the app must handle `permissionDenied` at any time.

## Privacy guarantees (implemented)

- Runtime binds to 127.0.0.1 only; per-process token; no network calls at runtime
  (model downloads are a separate, explicit script).
- No raw audio is written to disk; queues are cleared on session stop.
- Logs are JSON on stderr with no transcript text/audio/tokens; metrics carry counts and timings only.
- Pause (⌥P) immediately marks the source inactive; the runtime discards its audio.
- Listening state is always visible in the overlay status line and in the menu-bar title (`TP ●`).
- Session history is **off by default** (menu: "Save Session History", "Save Transcripts in History").
  With history off, no database file is created. The runtime discards the session context on stop;
  the overlay keeps the finalized transcript in memory until a new session, **Clear Conversation**,
  or app quit. "Delete All History…" removes saved history from disk (rows deleted, WAL truncated,
  `VACUUM`, `secure_delete`).

## Screen sharing and the overlay

The overlay sets `NSWindow.sharingType = .none`. Whether a conferencing app's screen share
honors it depends on the capture path the app uses and the macOS version — **not guaranteed**.
Until validated per app, assume the overlay may be visible in a shared full-screen capture:
share a single window instead of the whole screen, or hide the overlay with ⌥Space.
