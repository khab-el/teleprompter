# Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `You have not agreed to the Xcode license` | Building with the Xcode.app toolchain | Use `make` in `apps/macos` (CLT) or accept the license |
| `no such module 'Testing'` / `lib_TestingInterop.dylib` not loaded | Bare `swift test` under CLT | `make test` |
| Permission prompt again although the app is enabled in System Settings | App was rebuilt with an ad-hoc signature (grant is bound to the old build) | `tccutil reset ScreenCapture dev.local.aiteleprompter`, relaunch, allow; sign with a certificate (see permissions.md) |
| Overlay: "Runtime not found" | App bundle outside the repo in a dev build | Set `TELEPROMPTER_REPO_ROOT`, or build with `scripts/build_app.sh` (bundle in `dist/`) |
| `runtime.error ASR_MODEL_NOT_FOUND` | Models not downloaded / wrong dir | `scripts/download_models.sh asr`; check `TELEPROMPTER_MODELS_DIR` |
| `HTTP Error 429` while downloading | Hugging Face rate limit | Rerun `scripts/download_models.sh llm` later; downloads resume |
| sck-spike: permission NOT granted | Terminal/VS Code lacks Screen & System Audio Recording | Grant it, restart the terminal app |
| Transcript shows the user's own words as "remote" | Speakers instead of headphones (echo into system audio) | Use headphones (see ADR-0011) |
| First transcript is delayed by ~1.5 s | Remote ASR is preloaded on `session.start` (~1.4 s on M1 Pro); audio arriving earlier waits in the queue | Expected; start the session a moment before the call |
| A phrase you said appears once and is missing from "THEY SAID" | Echo guard dropped a remote segment matching your own recent speech | Use headphones; see ADR-0011 |
| `runtime: restarting (n)` in overlay | Runtime crashed or socket died | Check runtime stderr (JSON logs); after 5 failed attempts the state becomes ERROR |
