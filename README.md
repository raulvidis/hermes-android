# hermes-android

Give your AI agent hands. Remote Android device control for [hermes-agent](https://github.com/NousResearch/hermes-agent).

## How it works

```
Phone (home WiFi)  ──WebSocket──>  Hermes Server (cloud)  <──HTTP──  AI Agent
                                   relay on port 8766
```

The phone connects **out** to your Hermes server — works behind any NAT, no port forwarding, no VPN, no USB. Just a pairing code (12 characters on new installs).

## Repository Structure

This repo contains **two components**:

| Component | Path | Language | Purpose |
|-----------|------|----------|---------|
| **Android bridge app** | `hermes-android-bridge/` | Kotlin | Runs on the phone. Connects to server via WebSocket, executes commands via AccessibilityService |
| **Python toolset** | `tools/`, `tests/` | Python | Runs on the server. 42 `android_*` tools + WebSocket relay. Also lives in [hermes-agent](https://github.com/NousResearch/hermes-agent) as the production copy |

> **Note:** The Python code exists here for standalone development and testing (`pip install -e .`, `pytest`). The production copy is in the hermes-agent repo. The Android app does not use or depend on the Python files.

## Install as hermes-agent plugin (hermes-agent v0.3.0+)

```bash
curl -sSL https://raw.githubusercontent.com/raulvidis/hermes-android/main/install.sh | bash
```

Or manually:
```bash
mkdir -p ~/.hermes/plugins
cp -r hermes-android-plugin ~/.hermes/plugins/hermes-android
```

Restart hermes — run `/plugins` to verify. Should show: `✓ hermes-android v0.5.0 (42 tools)`

## Quick Start

### 1. Install the bridge app on your phone

**Option A — Download the prebuilt APK (easiest).** Every push to `main` automatically
publishes a fresh debug APK to the [**Latest Build**](https://github.com/raulvidis/hermes-android/releases/tag/latest-build)
release. Download the `hermes-android-<version>.apk` asset from there and install it — either
by opening the file on the device (enable "Install unknown apps" for your browser/file
manager when prompted) or via `adb install hermes-android-*.apk`.

**Option B — Build from source:**
```bash
cd hermes-android-bridge
./gradlew assembleDebug
adb install app/build/outputs/apk/debug/hermes-android-*.apk
```

> The APK is an unsigned **debug** build, which is why Android/Play Protect may warn on
> install — it is not yet published on the Play Store or F-Droid.

### 2. Grant permissions on the phone
- Open Hermes Bridge app
- Tap **Enable Accessibility Service** → find Hermes Bridge → toggle ON
- Tap **Enable Status Overlay** → grant permission
- Tap **Grant Screen Recording** → approve the system dialog (needed for `android_screen_record`)
- Grant additional runtime permissions in **Settings > Apps > Hermes Bridge > Permissions**:
  - **Microphone** — for `android_mic_record`
  - **Location** — for `android_location`
  - **Contacts** — for `android_search_contacts`
  - **SMS** — for `android_send_sms`
  - **Phone** — for `android_call` (direct dialing)
- Enable **Notification Listener** in **Settings > Apps > Special app access > Notification access** → enable Hermes Bridge (for `android_notifications` / `android_events`)

### 3. Connect to your Hermes server

Tell hermes (via Telegram, Discord, etc):
```
Connect to my phone, code is <CODE>
```
Where `<CODE>` is the pairing code shown in the app (12 characters on new installs; older 6-character codes still work).

Hermes will reply with the server address. Enter it in the app and tap **Connect**.

> Full install detail (permission → tool mapping, AAOS, persistent systemd relay) lives in [docs/install.md](docs/install.md).

### 4. Done
The agent can now control your phone. Try: "open Instagram", "take a screenshot", "what apps do I have?"

## Android Automotive OS (Car Head Units)

The bridge app can run on Android Automotive OS (AAOS) car head units. Phone-specific features (SMS, calls, contacts) gracefully return errors when the hardware is unavailable.

### Installation

1. Get the APK: download `hermes-android-<version>.apk` from the [Latest Build release](https://github.com/raulvidis/hermes-android/releases/tag/latest-build), or build it with `cd hermes-android-bridge && ./gradlew assembleDebug`
2. Sideload via ADB: `adb install hermes-android-*.apk`
   - USB: connect directly to the head unit's USB port
   - WiFi: `adb connect <head-unit-ip>:5555` then install
3. Grant Accessibility Service: **Settings > Accessibility > Hermes Bridge > Enable**
4. Grant overlay permission: **Settings > Apps > Special access > Draw over apps > Hermes Bridge**
5. Skip phone-specific permissions (SMS, calls, contacts) — not applicable

### Connection

The car head unit needs network access to reach the relay server:

- **USB tethering** (recommended): `adb forward tcp:8766 tcp:8766`, then enter `http://localhost:8766` in the app
- **WiFi**: enter the relay server's `http://<ip>:8766` in the app (both devices on same network)

### Limitations

| Tool | Status on AAOS |
|------|---------------|
| `android_send_sms` | Not available — returns error |
| `android_call` | Not available — returns error |
| `android_search_contacts` | Not available — returns error |
| `android_location` | Depends on car unit GPS configuration |
| `android_screen_record` | May behave differently (restricted MediaProjection on some OEMs) |

All other tools (tap, swipe, type, screenshot, read screen, open apps, etc.) work normally.


## Tools (42)

| Tool | Description |
|------|-------------|
| `android_setup` | Start relay and configure pairing code |
| `android_ping` | Check if phone is connected |
| `android_read_screen` | Get accessibility tree of current screen (System UI excluded by default; `include_system_ui=true` to include) |
| `android_screenshot` | Capture screenshot and send to user |
| `android_tap` | Tap by coordinates or node ID |
| `android_tap_text` | Tap element by visible text |
| `android_type` | Type into focused input field |
| `android_swipe` | Swipe up/down/left/right |
| `android_scroll` | Scroll screen or element |
| `android_open_app` | Launch app by package name |
| `android_press_key` | Press a global key: `back`, `home`, `recents`, `notifications`, `quick_settings`, `power`, `lock_screen`, `take_screenshot`, `wake` |
| `android_wait` | Wait for element to appear |
| `android_get_apps` | List installed apps |
| `android_current_app` | Get foreground app info |
| `android_long_press` | Long press by coordinates or node ID |
| `android_drag` | Drag from one point to another |
| `android_pinch` | Pinch zoom in/out at coordinates |
| `android_find_nodes` | Search accessibility nodes by text/class/clickable |
| `android_describe_node` | Get detailed info about a specific node |
| `android_screen_hash` | Get hash of current screen for change detection |
| `android_diff_screen` | Compare current screen against a previous hash |
| `android_location` | Get phone GPS location |
| `android_search_contacts` | Search contacts by name |
| `android_send_sms` | Send SMS to a phone number |
| `android_call` | Make a phone call or open dialer |
| `android_media` | Control media playback (play, pause, toggle, next, previous) |
| `android_macro` | Execute a sequence of android tool calls as ordered steps in one request |
| `android_send_intent` | Send an Android intent |
| `android_broadcast` | Send a broadcast intent |
| `android_clipboard_read` | Read clipboard contents |
| `android_clipboard_write` | Write text to clipboard |
| `android_notifications` | Read current notifications (dismissed ones only with `include_removed=true`) |
| `android_events` | Read recent accessibility events |
| `android_event_stream` | Stream accessibility events in real-time |
| `android_screen_record` | Record screen video for a duration |
| `android_mic_record` | Start a 16 kHz mono WAV recording (30-minute safety cap) |
| `android_mic_stop` | Stop and finalize the active recording |
| `android_mic_status` | Read recorder state and latest-file metadata |
| `android_mic_fetch` | Stream a completed WAV to a local `MEDIA:` file |
| `android_read_widgets` | Read home screen widgets |
| `android_speak` | Text-to-speech output |
| `android_speak_stop` | Stop text-to-speech |

Microphone recordings use the speech-oriented Android audio source with bounded
PCM gain. The bridge retains the 10 newest completed WAV files and removes older
ones after successful finalization.

## Permissions

| Permission | How to Grant | Required For |
|------------|-------------|--------------|
| Accessibility Service | App button → Settings > Accessibility | All tools (core requirement) |
| System Alert Window (Overlay) | App button → Settings > Draw over apps | Status overlay display |
| Screen Recording (MediaProjection) | App button → approve system dialog | `android_screen_record` |
| Microphone | Settings > Apps > Permissions > Microphone | `android_mic_record` |
| Location | Settings > Apps > Permissions > Location | `android_location` |
| Read Contacts | Settings > Apps > Permissions > Contacts | `android_search_contacts` |
| Send SMS | Settings > Apps > Permissions > SMS | `android_send_sms` |
| Call Phone | Settings > Apps > Permissions > Phone | `android_call` (auto-dial) |
| Notification Listener | Settings > Special app access > Notification access | `android_notifications`, `android_events` |

The manifest also declares `com.termux.permission.RUN_COMMAND` for the opt-in
**Termux Auto-Revival** switch in the app (default OFF): after repeated relay
failures it fires a Termux `RUN_COMMAND` intent to restart the stack, at most 3
times in total. It targets a fixed script path
(`~/.termux/boot/start-hermes.sh` inside Termux's home) that you must create
yourself, and needs Termux's *Allow external apps* enabled — see
[docs/configuration.md](docs/configuration.md) before turning it on.

## Architecture

**Android app (Kotlin):**
- AccessibilityService reads the UI tree and performs taps/types/swipes
- WebSocket client (OkHttp) connects out to the Hermes server
- Ktor HTTP server on port 8765 for local/USB development (fixed port, opt-in via the in-app toggle)
- Pairing code authentication
- Screenshot capture via AccessibilityService API
- Terminal-themed UI

**Server (Python):**
- WebSocket + HTTP relay (aiohttp) on port 8766
- Tools register into hermes-agent's tool registry
- Rate-limited authentication (5 attempts / 60s, then 5min block)
- Auto-detects server public IP for setup instructions
- Optional TLS: set `ANDROID_RELAY_CERT` + `ANDROID_RELAY_KEY` and the relay serves `https`/`wss` (see [docs/configuration.md](docs/configuration.md))

## Security

See [SECURITY.md](SECURITY.md) for details. Key points:
- Pairing code authentication with rate limiting. Rotating the code on the phone
  drops the live relay session and re-dials with the new one; `android_setup`
  pushes a new code to an already-running relay and closes sessions using the old
  one
- Phone connects out to the relay — and it listens on `0.0.0.0:8765` for direct
  USB/LAN use only when the in-app dev-server toggle is on (off by default),
  so relay-mode users expose nothing on the local network
- `wss://` when you ask for it: the scheme you type wins, and a bare relay host
  dials plaintext `ws://` (the phone cannot know whether the relay was given a
  certificate). `android_setup` prints the address with the scheme the relay is
  really serving — `wss://ip:8766` with `ANDROID_RELAY_CERT` + `ANDROID_RELAY_KEY`
  set, `ws://ip:8766` without — and the app draws a persistent red warning plus a
  toast on plaintext to a non-private host. Plaintext `ws://` allows command
  injection, not just sniffing, so keep it to a LAN you control. The app validates
  with the platform trust store, so the certificate must be CA-trusted — no
  self-signed certs, no pinning, no bypass
- Password fields are redacted from screen reads and events; screenshots and
  screen recordings are pixels and are not
- Full device access once paired (screen, input, microphone, SMS, calls, contacts,
  location, clipboard, notifications, intents) — only connect to trusted servers

## Development

```bash
# Python tests
pip install -e ".[dev]"
python -m pytest tests/

# Android build + unit tests
cd hermes-android-bridge
./gradlew testDebugUnitTest assembleDebug
```

## Roadmap

This is a working prototype. The vision: **give Hermes its own phone** — a fully autonomous mobile presence.

Shipped milestones live in the [CHANGELOG](CHANGELOG.md) — notifications, clipboard,
direct SMS/calls, location, microphone recording, screen-wake key, text-to-speech,
and a persistent systemd relay are all in. What's still ahead:

### Upcoming
- Server-side call counter to prevent tool call loops
- Better error reporting (screenshot + annotated explanation on failure)
- File transfer — send files/photos between phone and server
- Multiple phones — connect more than one device to the same relay
- Scheduled automations — "every morning, check my commute price on Bolt"
- Event triggers — "when a notification arrives from this app, do X"
- Macro recording — watch a workflow once, replay it on demand
- Phone call capability — answer and speak in calls using TTS/STT
- Voice assistant mode — always-listening on the phone, responds via speaker
- Call handling — answer, take a message, relay a callback
- Local model execution — run small models (Qwen 0.5B, Gemma 2B) on-device
- Offline fallback — basic commands work without server using an on-device model
- Hybrid routing — simple tasks locally, complex tasks to the server
- On-device app adapters — fast structured parsing without server round-trips
- iOS support via Shortcuts/accessibility bridge
- Web dashboard for monitoring phone activity
- Cross-app workflows — "find a restaurant on Maps, share on WhatsApp, book an Uber there"
- Dedicated "Hermes Phone" — a phone that boots straight into agent mode

## Links

- **hermes-agent**: [github.com/NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)
- **Community projects**: [COMMUNITY.md](COMMUNITY.md) — third-party tools built around hermes-android
