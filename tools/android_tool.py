"""
hermes-android tool — registers android_* tools into hermes-agent registry.

NOTE: This file must be kept in sync with hermes-android-plugin/android_tool.py.
      The only difference is the import path for android_relay (see android_setup).
      Apply any bug fixes or feature changes to BOTH files.

Tools registered:
  - android_ping            check bridge connectivity
  - android_read_screen     get accessibility tree of current screen
  - android_tap             tap at coordinates or by node id
  - android_tap_text        tap element by visible text
  - android_type            type text into focused field
  - android_swipe           swipe gesture
  - android_open_app        launch app by package name
  - android_press_key       press hardware/software key (back, home, recents)
  - android_screenshot      capture screenshot as base64
  - android_scroll          scroll in direction
  - android_wait            wait for element to appear
  - android_get_apps        list installed apps
  - android_current_app     get foreground app package name
  - android_setup           configure bridge URL and pairing code
  - android_clipboard_read  read phone clipboard
  - android_clipboard_write write text to phone clipboard
  - android_notifications   read recent phone notifications
  - android_long_press      long press for context menus, text selection
  - android_drag            drag from one point to another
  - android_describe_node   get detailed properties of a UI node
  - android_screen_hash     get lightweight hash for change detection
  - android_macro            execute a sequence of tool calls in order
  - android_location         get GPS location
  - android_send_sms         send SMS directly
  - android_call             initiate phone call
  - android_speak            speak text via TTS
  - android_speak_stop       stop TTS playback
  - android_events           read recent accessibility events
  - android_event_stream     enable/disable event capture
  - android_screen_record    record screen to video
  - android_mic_record       start microphone WAV recording
  - android_mic_stop         stop and finalize microphone recording
  - android_mic_status       inspect microphone recorder state
  - android_mic_fetch        stream a WAV to a local MEDIA file
  - android_read_widgets     read home-screen widgets
  - android_find_nodes       search UI nodes by text/class/clickable
  - android_diff_screen      diff screen against a previous hash
  - android_pinch            pinch zoom gesture
  - android_media            media playback control
  - android_search_contacts  search phone contacts
  - android_send_intent      launch an Android intent
  - android_broadcast        send a broadcast intent
"""

import atexit
import contextlib
import functools
import inspect
import ipaddress
import json
import logging
import os
import re
import tempfile
import time
import warnings
from collections.abc import Callable
from urllib.parse import quote, urlparse

import requests

# ── Config ────────────────────────────────────────────────────────────────────
#
# Architecture: Phone connects OUT to Hermes server via WebSocket (NAT-friendly).
# A relay server runs on localhost and bridges HTTP tool calls to the phone.
#
#   Tools ──HTTP──> Relay (localhost:8766) ──WebSocket──> Phone
#
# For local/USB dev, tools can also talk directly to the phone's HTTP server
# by setting ANDROID_BRIDGE_URL to the phone's IP.


_ENV_FILE_CACHE: dict | None = None


def _hermes_home() -> str:
    """Directory that holds .env. HERMES_HOME overrides ~/.hermes.

    Both the reader (_env_file_vars) and the writer (android_setup) must resolve
    it the same way: android_setup used Path.home(), so it wrote a file nothing
    read, and the test suite mutated the developer's real ~/.hermes/.env.
    """
    return os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")


def _env_file_vars() -> dict:
    """Parse ~/.hermes/.env once, cached.

    The gateway process does not always export every .env var into os.environ
    (it loads .env for its own config but the plugin runs in a context where
    ANDROID_BRIDGE_TOKEN may be missing).  Fall back to reading the file
    directly so auth works regardless of how the process was started.
    """
    global _ENV_FILE_CACHE
    if _ENV_FILE_CACHE is not None:
        return _ENV_FILE_CACHE
    _ENV_FILE_CACHE = {}
    env_path = os.path.join(_hermes_home(), ".env")
    try:
        with open(env_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                _ENV_FILE_CACHE[key.strip()] = value.strip().strip('"').strip("'")
    except Exception:  # noqa: BLE001 -- missing/unreadable .env is normal
        pass
    return _ENV_FILE_CACHE


def _env(key: str) -> str | None:
    """os.environ first, then ~/.hermes/.env as a fallback."""
    val = os.getenv(key)
    if val:
        return val
    return _env_file_vars().get(key)


def _bridge_url() -> str:
    """URL of the relay (default) or direct phone connection."""
    return _env("ANDROID_BRIDGE_URL") or "http://localhost:8766"


def _bridge_token() -> str | None:
    return _env("ANDROID_BRIDGE_TOKEN")


def _relay_port() -> int:
    return int(_env("ANDROID_RELAY_PORT") or "8766")


def _timeout() -> float:
    return float(_env("ANDROID_BRIDGE_TIMEOUT") or "30")


def _auth_headers() -> dict:
    """Build auth headers with pairing code if configured."""
    token = _bridge_token()
    if token:
        return {"Authorization": f"Bearer {token}"}
    return {}


def _bridge_request(verb: str, url: str, **kwargs):
    """One HTTP call to the bridge, with the TLS decision and its warning filter.

    Every bridge call site goes through here, so a new one cannot forget `verify`
    (F19) or the loopback-only warning filter that goes with relaxing it (F37).
    **Never** point this at a non-bridge URL: it attaches the pairing token, which
    is why `_get_public_ip()`'s calls to third-party IP-echo services do not use it.
    """
    kwargs.setdefault("headers", _auth_headers())
    kwargs.setdefault("timeout", _timeout())
    verify = _bridge_tls_verify()
    kwargs["verify"] = verify
    if not verify:
        # F37: one narrow, message-pinned filter for the loopback hosts, installed
        # once — not a per-call swap of the process-wide filter list.
        _install_loopback_warning_filter()
    return getattr(requests, verb)(url, **kwargs)


# Hosts that mean "this machine". An https:// bridge URL aimed at one of these is
# the relay's own loopback listener, which is the case _bridge_tls_verify relaxes.
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


# The warning urllib3 emits for an unverified HTTPS request, pinned to the loopback
# hosts `_bridge_tls_verify()` relaxes for and to nothing else (review F37).
#
# The message text is urllib3's own, from `connectionpool.py::_validate_conn`:
#   f"Unverified HTTPS request is being made to host '{conn.host}'. ..."
# `conn.host` comes from `urllib3.util.parse_url(url).host`, which keeps the
# brackets on an IPv6 literal — `https://[::1]:8766` arrives as `[::1]`, so the
# bracketed alternative is not optional. `warnings.filterwarnings` compiles the
# message case-insensitively and matches it at the start, which covers a URL whose
# host was written in upper case.
#
# `TestBridgeTlsVerification` re-derives every one of those host forms through
# `parse_url` and asserts the filter swallows exactly them, so a urllib3 that
# changes the wording fails a test rather than silently starting to shout.
_LOOPBACK_INSECURE_REQUEST_MESSAGE = (
    r"Unverified HTTPS request is being made to host "
    r"'(localhost|127\.0\.0\.1|::1|\[::1\])'"
)


def _install_loopback_warning_filter() -> None:
    """Install the loopback-only insecure-request filter, once (review F37).

    F19's first attempt called `urllib3.disable_warnings()`, which silences the
    whole category process-wide and permanently; F33 replaced that with a per-call
    `warnings.catch_warnings()`, which was correctly scoped but swaps the
    *process-wide* filter list for the duration of the block and is documented as
    not thread-safe — and it bumps the filter version on every call, invalidating
    every module's `__warningregistry__` cache. A gateway serving tool calls on
    several threads could have one call's context suppress, or un-suppress, another
    call's warning.

    One narrow filter, installed once, is both safer and cheaper: it matches on the
    message, so an unverified request to any other host still warns, and nothing is
    swapped at request time.
    """
    try:
        from urllib3.exceptions import InsecureRequestWarning
    except Exception:  # noqa: BLE001 -- urllib3 absent: nothing to filter
        return
    # Idempotent by inspection rather than by a module flag. A flag is wrong the
    # first time anything else replaces `warnings.filters` — which is exactly what
    # `warnings.catch_warnings()` does, legitimately, in any library that uses it —
    # and then the filter is gone while the flag still says it is installed. The
    # scan is a handful of tuples on the unverified-loopback path only, and
    # `filterwarnings` (which bumps the filter version, invalidating every module's
    # `__warningregistry__`) runs only when the entry really is missing. It also
    # keeps the two copies of this file, loaded side by side in some deployments,
    # from stacking duplicate filters.
    for entry in warnings.filters:
        if (
            entry[2] is InsecureRequestWarning
            and getattr(entry[1], "pattern", None) == _LOOPBACK_INSECURE_REQUEST_MESSAGE
        ):
            return
    warnings.filterwarnings(
        "ignore",
        category=InsecureRequestWarning,
        message=_LOOPBACK_INSECURE_REQUEST_MESSAGE,
    )


def _bridge_tls_verify() -> bool:
    """What `requests` verifies the bridge certificate against (review F19).

    With `ANDROID_RELAY_CERT`/`ANDROID_RELAY_KEY` set, the relay's TLS site is its
    *only* site — aiohttp serves the whole app over that one `ssl_context`, so the
    `/ws` route the phone dials and the HTTP routes the tools call are the same
    listener. `ANDROID_BRIDGE_URL` therefore has to be `https://`, and it still
    cannot verify: the certificate is issued for the relay's public name, never
    for `localhost`, so hostname verification fails on the loopback URL by
    construction.

    Verification is switched off for a **loopback** bridge URL only. That traffic
    never leaves the machine, and an attacker positioned to intercept it already
    has local code execution — and can read `~/.hermes/.env`, the file holding the
    Bearer token, directly. Nothing is given up that was not already theirs, and
    it is strictly better than the plaintext `http://localhost` this replaces.
    Any other `https://` bridge URL — a remote relay, a reverse proxy, a direct
    phone connection over TLS — keeps full verification.
    """
    url = _bridge_url()
    if not url.lower().startswith("https://"):
        return True
    host = urlparse(url).hostname
    # The warning this decision provokes is silenced by one narrow, message-pinned
    # filter covering exactly these hosts — never for the whole category, and never
    # per call (reviews F33, F37).
    return host is None or host.strip("[]").lower() not in _LOOPBACK_HOSTS


def _relay_tls_enabled() -> bool:
    """True when the relay terminates TLS itself.

    Read here rather than through `android_relay.is_tls_configured()` because
    `android_setup` writes `ANDROID_BRIDGE_URL` *before* it imports the relay
    module — the scheme has to be decided first. Both read the same two variables
    with the same both-paths rule, and
    `TestAndroidSetup::test_the_tls_predicate_agrees_with_the_relay` pins them
    together so they cannot drift the way `get_relay_url()` did (RELAY-2).
    """
    return bool(_env("ANDROID_RELAY_CERT")) and bool(_env("ANDROID_RELAY_KEY"))


def _relay_bridge_url(port: int, tls: bool) -> str:
    """The `ANDROID_BRIDGE_URL` the tools use to reach the relay just started.

    F19: this was hardcoded `http://`. When the relay has a certificate its whole
    site is TLS, so that URL no longer spoke HTTP and every tool call failed —
    including the `android_ping()` an agent runs right after setup to check the
    pairing worked.
    """
    return f"{'https' if tls else 'http'}://localhost:{port}"


# ── MEDIA temp-file retention (PY-2) ─────────────────────────────────────────
#
# Screenshots, screen recordings and microphone WAVs are rendered content from
# arbitrary apps: banking balances, message threads, health data, and the pairing
# code whenever the Bridge app is on screen. AGENTS.md is explicit that a MEDIA:
# path is a temp file to relay, not to persist, and android_mic_fetch already
# unlinked on its error path — but the success paths of all three left the file in
# /tmp for the lifetime of the filesystem.
#
# The file cannot be deleted inline: the gateway reads MEDIA:<path> after the tool
# returns. So this process deletes everything it created when it exits, and every
# time it creates one it sweeps stale leftovers from earlier (possibly crashed)
# runs — rate-limited, because the sweep walks the whole temp dir. Both are
# best-effort: a cleanup failure must never fail a tool call.
_MEDIA_TEMP_PREFIXES = ("android_screenshot_", "android_record_", "android_mic_")
_MEDIA_TEMP_MAX_AGE_SECONDS = 60 * 60
# How often a MEDIA file creation may trigger the stale sweep. A gateway is a
# long-lived process, so a once-per-process latch meant it cleaned up exactly once
# and kept every later screenshot and recording on disk until it exited.
_MEDIA_TEMP_SWEEP_INTERVAL_SECONDS = 60
_media_temp_files: set = set()
_media_temp_atexit_registered = False
_media_temp_last_sweep = 0.0


def _register_media_temp(path: str) -> str:
    """Track a MEDIA temp file for deletion at process exit and return it."""
    global _media_temp_atexit_registered
    try:
        if not _media_temp_atexit_registered:
            atexit.register(_delete_media_temp_files)
            _media_temp_atexit_registered = True
        _media_temp_files.add(path)
        _sweep_stale_media_temps()
    except Exception:  # noqa: BLE001 -- best-effort registry: never fail a tool call
        pass
    return path


def _delete_media_temp_files() -> None:
    """Remove every MEDIA temp file this process created."""
    for path in list(_media_temp_files):
        with contextlib.suppress(OSError):
            os.unlink(path)
    _media_temp_files.clear()


def _sweep_stale_media_temps(max_age_seconds: int = _MEDIA_TEMP_MAX_AGE_SECONDS) -> None:
    """Delete our own stale MEDIA files left in the temp dir, at most once a minute.

    Only files whose name starts with one of our prefixes and whose mtime is older
    than *max_age_seconds* are touched, so a file another live session is about to
    relay is never deleted — including the one this call is registering for.

    Rate-limited rather than latched. A `_media_temp_swept` flag made this a
    once-per-process event, which is the wrong shape for the process that actually
    runs it: a gateway stays up for days, so it swept on the first screenshot and
    never again, and every later screenshot, screen recording and microphone WAV
    stayed in the temp dir until the process happened to exit. The interval is what
    keeps the sweep off the hot path — it lists the whole temp dir, so it cannot run
    for every MEDIA file created.

    The same pass prunes `_media_temp_files` of paths that no longer exist, so the
    registry is bounded by the files actually on disk rather than by how long the
    process has been up (review F28).
    """
    global _media_temp_last_sweep
    now = time.time()
    if now - _media_temp_last_sweep < _MEDIA_TEMP_SWEEP_INTERVAL_SECONDS:
        return
    _media_temp_last_sweep = now

    # Drop registered paths whose file is already gone — deleted by this sweep, by
    # an earlier one, or by anything else. The registry was only ever added to, so a
    # gateway that runs for days accumulated one dead path per screenshot, screen
    # recording and microphone fetch, and atexit then walked a list of nothing
    # (review F28). Pruned before the listing so an unreadable temp dir does not
    # also stop this.
    for path in list(_media_temp_files):
        try:
            if not os.path.exists(path):
                _media_temp_files.discard(path)
        except OSError:
            pass

    cutoff = now - max_age_seconds
    try:
        names = os.listdir(tempfile.gettempdir())
    except OSError:
        return
    for name in names:
        if not name.startswith(_MEDIA_TEMP_PREFIXES):
            continue
        candidate = os.path.join(tempfile.gettempdir(), name)
        try:
            if os.path.isfile(candidate) and os.path.getmtime(candidate) < cutoff:
                os.unlink(candidate)
                # Same pass as the prune above, which ran before this file was
                # deleted — so drop it here too, or a path this sweep just removed
                # stays registered until the next one.
                _media_temp_files.discard(candidate)
        except OSError:
            pass


# ── Ping cache (finding #50) ────────────────────────────────────────────────
# _check_requirements is registered as check_fn for every tool; without a
# cache a registry sweep fires dozens of HTTP round-trips (or 2s timeouts
# when the phone is absent). Cache the last result for a few seconds
# in-process.
_PING_CACHE_TTL = 5.0
_ping_cache: dict = {"at": 0.0, "result": False}


def _check_requirements() -> bool:
    """Returns True if the relay is running and a phone is connected."""
    now = time.monotonic()
    if now - _ping_cache["at"] < _PING_CACHE_TTL:
        return _ping_cache["result"]
    try:
        r = _bridge_request("get", f"{_bridge_url()}/ping", timeout=2)
        if r.status_code == 200:
            data = r.json()
            result = bool(
                data.get("phone_connected", False)
                or data.get("accessibilityService", False)
            )
        else:
            result = False
    except Exception:  # noqa: BLE001 -- absence is the normal offline case
        result = False
    _ping_cache["at"] = now
    _ping_cache["result"] = result
    return result


def _extract_response(r: requests.Response) -> dict:
    """Extract JSON from a response, preserving error body on HTTP errors."""
    try:
        body = r.json()
    except (ValueError, requests.exceptions.JSONDecodeError):
        body = {"error": r.text or f"HTTP {r.status_code}"}

    if not r.ok:
        # If the body doesn't already have an error key, wrap it
        if "error" not in body:
            body = {"error": body}
        raise requests.exceptions.HTTPError(json.dumps(body), response=r)

    return body


def _safe_error(exc: Exception) -> str:
    """Describe an exception without saying how the bridge is reached.

    ``requests`` puts the host, the port and the whole request URL — query
    string included, so a contact name for android_search_contacts — into its
    exception text. Returning ``str(e)`` therefore handed the agent the server
    IP and, for the GET tools, its own arguments as PII (AGENTS.md allows
    neither in a tool response). Report the exception class plus a generic
    reason instead, the way android_mic_fetch already does (#99).

    Two kinds of message carry nothing to hide and are kept verbatim:

    * an ``HTTPError`` from ``_extract_response``, whose text is the bridge's
      own error body. That is the actionable half — "SEND_SMS permission not
      granted" — and it is built from the response, never from the request URL.
    * anything outside ``requests`` (a local ``OSError``, a ``ValueError``, a
      handler's ``TypeError``): the real cause, with no connection detail in it.
    """
    if isinstance(exc, requests.exceptions.HTTPError):
        message = str(exc)
        if not message:
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            return f"HTTPError: HTTP {status}" if status else "HTTPError: HTTP error"
        # _extract_response serialises the bridge's error body into the exception
        # so that it survives to here, and every caller then files it under an
        # "error" key of its own — which lands a JSON document inside a JSON
        # string, {"error": "{\"error\": \"not paired\"}"}. Take the one
        # wrapper it added back off. A body that is anything but that single key
        # is left alone, so a bridge sending {"error": ..., "code": ...} keeps
        # both fields rather than having one dropped for tidiness.
        try:
            body = json.loads(message)
        except ValueError:
            return message
        if isinstance(body, dict) and list(body) == ["error"]:
            inner = body["error"]
            return inner if isinstance(inner, str) else json.dumps(inner)
        return message
    if isinstance(exc, requests.exceptions.Timeout):
        reason = "bridge request timed out"
    elif isinstance(exc, requests.exceptions.RequestException):
        reason = "bridge unreachable (connection refused)"
    else:
        return str(exc)
    return f"{type(exc).__name__}: {reason}"


logger = logging.getLogger(__name__)


def _tool(fn):
    """Wrap a tool impl: log the traceback, return the error envelope.

    Finding #38 — replaces ~40 copies of `except Exception: return
    {"error": str(e)}` that swallowed tracebacks and made transport errors
    indistinguishable from phone errors. The output shape is unchanged
    (`{"error": ...}` — pinned by the PII-wording tests), only now every
    failure also leaves a server-side trace.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            logger.exception("android tool %s failed", fn.__name__)
            return json.dumps({"error": _safe_error(e)})

    return wrapper


def _reject_unknown_kwargs(kwargs: dict, fn_name: str) -> None:
    """Finding #59: misspelled agent arguments must error, not vanish."""
    if kwargs:
        unexpected = sorted(kwargs)
        raise TypeError(
            f"{fn_name}() got unexpected keyword argument(s): {', '.join(unexpected)}"
        )


def _call_handler(fn_name: str, fn, args, kw):
    """Strict macro/registry dispatch (finding #59).

    Unknown keyword args are rejected instead of swallowed, and args must
    be a dict — a misspelled agent argument raises instead of silently
    calling the tool with defaults. The signature check runs here, outside
    the tool's @_tool wrapper: a binding TypeError used to fire before the
    handler body's try/except, and the macro reports a raise differently
    from a returned error.
    """
    _reject_unknown_kwargs(kw, fn_name)
    if not isinstance(args, dict):
        raise TypeError(f"{fn_name}() args must be a dict, got {type(args).__name__}")
    params = inspect.signature(fn).parameters
    if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        _reject_unknown_kwargs(
            {k: True for k in args if k not in params}, fn_name
        )
    return fn(**args)


def _post(path: str, payload: dict) -> dict:
    r = _bridge_request("post", f"{_bridge_url()}{path}", json=payload)
    return _extract_response(r)


def _get(path: str) -> dict:
    r = _bridge_request("get", f"{_bridge_url()}{path}")
    return _extract_response(r)


# ── Tool implementations ───────────────────────────────────────────────────────


def android_ping() -> str:
    try:
        data = _get("/ping")
    except Exception as e:
        logger.exception("android tool android_ping failed")
        return json.dumps({"status": "error", "message": _safe_error(e)})
    # A 200 whose body is not JSON comes back from _extract_response as
    # {"error": <raw text>} — a proxy error page, not a healthy bridge. The
    # other tools pass that shape straight through, so it reads as a failure;
    # ping is the one tool that overlays a "status" of its own, and answering
    # "ok" here is the wrong signal exactly when the relay is handing back
    # somebody else's error page.
    if isinstance(data, dict) and "error" in data:
        return json.dumps({"status": "error", "message": data["error"]})
    return json.dumps({"status": "ok", "bridge": data})


@_tool
def android_read_screen(include_bounds: bool = False, include_system_ui: bool = False) -> str:
    """
    Returns the accessibility tree of the current screen as JSON.
    Each node has: nodeId, text, contentDescription, className,
                   clickable, focusable, bounds (if include_bounds=True)

    System UI (status bar, navigation bar) is excluded by default for token
    efficiency. Set include_system_ui=True to include it. For navigation, prefer
    android_press_key("back"|"home"|"recents") — it does not need nav-bar nodes.
    """
    data = _get(
        f"/screen?bounds={str(include_bounds).lower()}"
        f"&system_ui={str(include_system_ui).lower()}"
    )
    return json.dumps(data)


@_tool
def android_tap(
    x: int | None = None, y: int | None = None, node_id: str | None = None
) -> str:
    """
    Tap at screen coordinates (x, y) or by accessibility node_id.
    Prefer node_id when available — it's more reliable than coordinates.
    """
    payload = {}
    if node_id:
        payload["nodeId"] = node_id
    elif x is not None and y is not None:
        payload["x"] = x
        payload["y"] = y
    else:
        return json.dumps({"error": "Provide either (x, y) or node_id"})
    data = _post("/tap", payload)
    return json.dumps(data)


@_tool
def android_tap_text(text: str, exact: bool = False) -> str:
    """
    Tap the first element whose visible text matches `text`.
    exact=False uses contains matching. exact=True requires full match.
    Useful when you can see text on screen but don't have node IDs.
    """
    data = _post("/tap_text", {"text": text, "exact": exact})
    return json.dumps(data)


@_tool
def android_type(text: str, clear_first: bool = False) -> str:
    """
    Type text into the currently focused input field.
    Set clear_first=True to clear existing content before typing.
    """
    data = _post("/type", {"text": text, "clearFirst": clear_first})
    return json.dumps(data)


@_tool
def android_swipe(direction: str, distance: str = "medium") -> str:
    """
    Swipe in direction: up, down, left, right.
    distance: short, medium, long
    """
    data = _post("/swipe", {"direction": direction, "distance": distance})
    return json.dumps(data)


@_tool
def android_open_app(package: str) -> str:
    """
    Launch an app by its package name.
    Common packages:
      com.ubercab        - Uber
      com.whatsapp       - WhatsApp
      com.spotify.music  - Spotify
      com.google.android.apps.maps - Google Maps
      com.android.chrome - Chrome
      com.google.android.gm - Gmail
    """
    data = _post("/open_app", {"package": package})
    return json.dumps(data)


@_tool
def android_press_key(key: str) -> str:
    """
    Press a key. Supported keys:
      back, home, recents, power, notifications,
      quick_settings, lock_screen, take_screenshot, wake
    (wake = turn the screen on; power = long-press power menu)
    """
    data = _post("/press_key", {"key": key})
    return json.dumps(data)


@_tool
def android_screenshot() -> str:
    """
    Capture a screenshot of the Android screen.
    Saves to a temp file and returns the path.
    The gateway will auto-send the image to the user via MEDIA: tag.
    """
    import base64
    import tempfile

    data = _get("/screenshot")
    if "error" in data:
        return json.dumps(data)

    # Extract base64 image from the nested result
    result = data.get("data", data)
    img_b64 = result.get("image", "")
    if not img_b64:
        return json.dumps({"error": "No image data returned"})

    # Save to temp file
    img_bytes = base64.b64decode(img_b64)
    tmp = tempfile.NamedTemporaryFile(  # noqa: SIM115 -- handle must outlive the call
        suffix=".jpg", prefix="android_screenshot_", delete=False
    )
    tmp.write(img_bytes)
    tmp.close()

    w = result.get("width", "?")
    h = result.get("height", "?")

    return f"Screenshot captured ({w}x{h})\nMEDIA:{_register_media_temp(tmp.name)}"


@_tool
def android_scroll(direction: str, node_id: str | None = None) -> str:
    """
    Scroll within a scrollable element or the whole screen.
    direction: up, down, left, right
    """
    payload = {"direction": direction}
    if node_id:
        payload["nodeId"] = node_id
    data = _post("/scroll", payload)
    return json.dumps(data)


@_tool
def android_wait(
    text: str | None = None, class_name: str | None = None, timeout_ms: int = 5000
) -> str:
    """
    Wait for an element to appear on screen.
    Polls every 500ms up to timeout_ms.
    Returns the matching node if found, error if timeout.
    """
    payload = {"timeoutMs": timeout_ms}
    if text:
        payload["text"] = text
    if class_name:
        payload["className"] = class_name
    data = _post("/wait", payload)
    return json.dumps(data)


@_tool
def android_get_apps() -> str:
    """List all installed apps with their package names and labels."""
    data = _get("/apps")
    return json.dumps(data)


@_tool
def android_current_app() -> str:
    """Get the package name and activity of the current foreground app."""
    data = _get("/current_app")
    return json.dumps(data)


@_tool
def android_clipboard_read() -> str:
    """
    Read the current text content of the Android device clipboard.
    Returns the clipboard text or empty string if clipboard is empty.
    """
    data = _get("/clipboard")
    return json.dumps(data)


@_tool
def android_clipboard_write(text: str) -> str:
    """
    Write text to the Android device clipboard.
    Useful for pasting into input fields or sharing text between apps.
    """
    data = _post("/clipboard", {"text": text})
    return json.dumps(data)


@_tool
def android_notifications(limit: int = 50, since: int = 0, include_removed: bool = False) -> str:
    """
    Read recent notifications from the Android device.
    Requires notification listener permission to be enabled.
    Returns list of notifications with package, title, text, and timestamp.
    Use since (unix ms) to get only notifications after a given time.
    Dismissed notifications are excluded unless include_removed=true.
    """
    removed_param = "&include_removed=true" if include_removed else ""
    data = _get(f"/notifications?limit={limit}&since={since}{removed_param}")
    return json.dumps(data)


@_tool
def android_long_press(
    x: int | None = None,
    y: int | None = None,
    node_id: str | None = None,
    duration: int = 500,
) -> str:
    """
    Perform a long press at coordinates (x, y) or on a node by node_id.
    Default duration is 500ms. Useful for context menus, widget moving, text selection.
    """
    payload = {"duration": duration}
    if node_id:
        payload["nodeId"] = node_id
    elif x is not None and y is not None:
        payload["x"] = x
        payload["y"] = y
    else:
        return json.dumps({"error": "Provide either (x, y) or node_id"})
    data = _post("/long_press", payload)
    return json.dumps(data)


@_tool
def android_drag(
    start_x: int, start_y: int, end_x: int, end_y: int, duration: int = 500
) -> str:
    """
    Drag from (start_x, start_y) to (end_x, end_y).
    Useful for rearranging apps, pulling notification shade, map pin dragging.
    """
    data = _post(
        "/drag",
        {
            "startX": start_x,
            "startY": start_y,
            "endX": end_x,
            "endY": end_y,
            "duration": duration,
        },
    )
    return json.dumps(data)


@_tool
def android_describe_node(node_id: str) -> str:
    """
    Get detailed properties of a specific UI node by its node_id.
    Returns all properties including checked state, hint text, bounds, child count, etc.
    """
    data = _post("/describe_node", {"nodeId": node_id})
    return json.dumps(data)


@_tool
def android_screen_hash() -> str:
    """
    Get a hash of the current screen content. Lightweight alternative to
    android_read_screen for detecting screen changes. Use in polling loops
    to avoid transferring the full accessibility tree repeatedly.
    """
    data = _get("/screen_hash")
    return json.dumps(data)


# Finding #11: macro guardrails. A malformed or agent-generated macro must
# not loop forever, re-pair mid-run, or park the gateway on a fixed sleep.
_MACRO_MAX_STEPS = 20
_MACRO_FORBIDDEN_STEPS = frozenset({"android_macro", "android_setup"})
_MACRO_TIMEOUT_MS = 5 * 60 * 1000
_MACRO_DEFAULT_STEP_DELAY_MS = 500


def android_macro(
    steps: list,
    name: str = "unnamed",
    step_delay_ms: int = _MACRO_DEFAULT_STEP_DELAY_MS,
    macro_timeout_ms: int = _MACRO_TIMEOUT_MS,
    max_steps: int = _MACRO_MAX_STEPS,
) -> str:
    """
    Execute a sequence of android tool calls in order.
    Each step is a dict with 'tool' (tool name) and 'args' (dict of arguments).
    Stops on first failure. Use for automating repeated workflows.

    Guardrails: at most max_steps steps (default 20); steps naming
    android_macro/android_setup are rejected (no recursion or mid-run
    re-pairing); total wall-clock budget macro_timeout_ms; step_delay_ms
    between steps is configurable.
    """
    import time as _time

    if isinstance(steps, (list, tuple)) and len(steps) > max_steps:
        return json.dumps(
            {
                "error": (
                    f"Too many steps ({len(steps)} > max {max_steps}); "
                    "split the workflow"
                ),
                "completed": 0,
                "results": [],
            }
        )
    started = _time.monotonic()
    timeout_s = max(0, macro_timeout_ms) / 1000.0

    # `steps` is model-authored JSON, so it can arrive as anything at all.
    # enumerate(None) raises TypeError out here where no per-step handling can
    # reach it, and a bare string iterates — every character becoming a
    # "malformed step" instead of one clear complaint about the argument.
    if not isinstance(steps, (list, tuple)):
        return json.dumps(
            {
                "error": (
                    "steps must be a list of {'tool': ..., 'args': {...}} objects, "
                    f"got {type(steps).__name__}"
                ),
                "completed": 0,
                "results": [],
            }
        )

    results = []
    for i, step in enumerate(steps):
        try:
            # Validated inside the per-step error handling on purpose: reading
            # step.get("tool") outside it let an AttributeError escape the tool
            # call when a model sent ["android_tap"] or [null], aborting the
            # agent turn instead of reporting a step failure.
            if not isinstance(step, dict):
                raise TypeError(
                    "expected an object with 'tool' and 'args', "
                    f"got {type(step).__name__}"
                )
            tool_name = step.get("tool", "")
            if not isinstance(tool_name, str):
                raise TypeError(
                    f"'tool' must be a tool name string, got {type(tool_name).__name__}"
                )
            args = step.get("args", {})
            if not isinstance(args, dict):
                raise TypeError(f"'args' must be an object, got {type(args).__name__}")
        except TypeError as e:
            return json.dumps(
                {
                    "error": f"Step {i} is malformed: {e}",
                    "completed": i,
                    "results": results,
                }
            )

        if tool_name in _MACRO_FORBIDDEN_STEPS:
            return json.dumps(
                {
                    "error": f"Step {i} ({tool_name}) is not allowed inside a macro",
                    "completed": i,
                    "results": results,
                }
            )

        if _time.monotonic() - started > timeout_s:
            return json.dumps(
                {
                    "error": f"Macro timed out after {macro_timeout_ms}ms at step {i}",
                    "completed": i,
                    "results": results,
                }
            )

        handler = _HANDLERS.get(tool_name)
        if handler is None:
            return json.dumps(
                {
                    "error": f"Step {i}: unknown tool '{tool_name}'",
                    "completed": i,
                    "results": results,
                }
            )

        try:
            result_str = handler(args)
            result = (
                json.loads(result_str) if isinstance(result_str, str) else result_str
            )
            results.append({"step": i, "tool": tool_name, "result": result})

            # A failure is either an explicit success=False (action ran but
            # was rejected) or an "error"-keyed transport/exception result
            # (no "success" key) — the latter previously defaulted to True and
            # let the macro silently continue past a real network/JSON error.
            if isinstance(result, dict) and (
                result.get("success") is False or "error" in result
            ):
                return json.dumps(
                    {
                        "error": f"Step {i} ({tool_name}) failed",
                        "completed": i,
                        "results": results,
                    }
                )
        except Exception as e:
            logger.exception("android_macro step %d (%s) failed", i, tool_name)
            return json.dumps(
                {
                    "error": f"Step {i} ({tool_name}) raised: {_safe_error(e)}",
                    "completed": i,
                    "results": results,
                }
            )

        if step_delay_ms > 0 and i < len(steps) - 1:
            _time.sleep(step_delay_ms / 1000.0)

    return json.dumps(
        {"success": True, "name": name, "completed": len(steps), "results": results}
    )


@_tool
def android_location() -> str:
    """
    Get the phone's current GPS location (latitude, longitude, accuracy).
    Requires location services to be enabled on the phone.
    """
    data = _get("/location")
    return json.dumps(data)


@_tool
def android_send_sms(to: str, body: str) -> str:
    """
    Send an SMS message directly without navigating the UI.
    Requires SMS permission on the phone.
    Destructive action — confirm recipient and message with the user first.

    Call it once. The response carries a status and a segment tally: "sent" (the
    radio confirmed every segment), "failed" (every segment reported and none
    succeeded, so the message did not go out and a retry is safe),
    "partially_sent" (some segments were confirmed and one failed), or
    "queued_unconfirmed" — which covers every case where something is unknown, not
    only "the radio stayed quiet": no send report arrived in time, or only some
    segments were confirmed before the window closed, or a segment failed while
    others never reported at all. Never resend on "partially_sent" or
    "queued_unconfirmed": the recipient already has something, and a retry delivers
    it twice. Only "failed" is safe to retry.
    """
    data = _post("/send_sms", {"to": to, "body": body})
    return json.dumps(data)


@_tool
def android_call(number: str) -> str:
    """
    Initiate a phone call directly. Requires CALL_PHONE permission.
    The call UI will open on the phone.
    Destructive action — confirm the number with the user first.
    """
    data = _post("/call", {"number": number})
    return json.dumps(data)


@_tool
def android_speak(text: str, flush: bool = False) -> str:
    """
    Speak text aloud through the phone's speaker using text-to-speech.
    Use flush=True to interrupt current speech and speak immediately.
    """
    data = _post("/speak", {"text": text, "queue": 0 if flush else 1})
    return json.dumps(data)


@_tool
def android_speak_stop() -> str:
    """Stop any ongoing text-to-speech on the phone."""
    data = _post("/stop_speaking", {})
    return json.dumps(data)


@_tool
def android_events(limit: int = 50, since: int = 0) -> str:
    """
    Read recent accessibility events from the phone in real-time.
    Events include clicks, text changes, window transitions, scrolls, etc.
    Use since (unix ms) to get only events after a given time.
    Useful for detecting what the user is doing or what changed.

    Capture is off by default: call android_event_stream(True) first, otherwise
    this returns an empty list with "streaming": false. Password fields are
    redacted on the device before they are ever stored.
    """
    data = _get(f"/events?limit={limit}&since={since}")
    return json.dumps(data)


@_tool
def android_event_stream(enabled: bool = True) -> str:
    """
    Enable or disable real-time accessibility event streaming.
    When enabled, events are captured and stored for retrieval via android_events.
    Disable to stop capturing and clear the event buffer.
    """
    data = _post("/events/stream", {"enabled": enabled})
    return json.dumps(data)


@_tool
def android_screen_record(duration_ms: int = 5000) -> str:
    """
    Record a short video clip of the Android screen (default 5 seconds).
    Requires MediaProjection permission (granted via prompt on first use).
    Returns base64-encoded MP4 video. Save to file for playback.
    """
    import base64
    import tempfile

    data = _post("/screen_record", {"durationMs": duration_ms})
    if isinstance(data, dict) and data.get("success") and "data" in data:
        video_data = data["data"]
        video_b64 = video_data.get("video", "")
        if video_b64:
            video_bytes = base64.b64decode(video_b64)
            tmp = tempfile.NamedTemporaryFile(  # noqa: SIM115 -- handle must outlive the call
                suffix=".mp4", prefix="android_record_", delete=False
            )
            tmp.write(video_bytes)
            tmp.close()
            w = video_data.get("width", "?")
            h = video_data.get("height", "?")
            return f"Screen recorded ({w}x{h}, {duration_ms}ms)\nMEDIA:{_register_media_temp(tmp.name)}"
    return json.dumps(data)


@_tool
def android_mic_record(duration: int = 0) -> str:
    """Start PCM16/WAV recording; duration=0 records until stopped (30-minute cap)."""
    if isinstance(duration, bool) or not isinstance(duration, int) or duration < 0 or duration > 1800:
        return json.dumps({"error": "duration must be between 0 and 1800 seconds"})
    return json.dumps(_post("/mic_start", {"duration": duration}))


@_tool
def android_mic_stop() -> str:
    """Stop the active microphone recording and finalize its WAV file."""
    return json.dumps(_post("/mic_stop", {}))


@_tool
def android_mic_status() -> str:
    """Return recorder phase plus metadata for the latest completed WAV."""
    return json.dumps(_get("/mic_status"))


def android_mic_fetch(remote_path: str = "") -> str:
    """Stream the latest (or named) WAV to a temporary local MEDIA path."""
    if not isinstance(remote_path, str):
        return json.dumps({"error": "remote_path must be a WAV filename"})
    if remote_path and (
        os.path.basename(remote_path) != remote_path
        or not remote_path.lower().endswith(".wav")
    ):
        return json.dumps({"error": "remote_path must be a WAV filename, not a path"})

    import tempfile

    temp_path = None
    try:
        params = {"name": remote_path} if remote_path else None
        with _bridge_request(
            "get",
            f"{_bridge_url()}/mic_file",
            params=params,
            stream=True,
        ) as response:
            if response.status_code >= 400:
                try:
                    return json.dumps(response.json())
                except ValueError:
                    return json.dumps({"error": f"Microphone download failed (HTTP {response.status_code})"})

            expected = response.headers.get("Content-Length")
            expected_size = int(expected) if expected and expected.isdigit() else None
            if expected_size is not None and expected_size > 256 * 1024 * 1024:
                return json.dumps({"error": "Microphone recording exceeds the download limit"})

            written = 0
            prefix = bytearray()
            with tempfile.NamedTemporaryFile(
                suffix=".wav",
                prefix="android_mic_",
                delete=False,
            ) as output:
                temp_path = output.name
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > 256 * 1024 * 1024:
                        raise ValueError("Microphone recording exceeds the download limit")
                    if len(prefix) < 12:
                        prefix.extend(chunk[: 12 - len(prefix)])
                    output.write(chunk)

        if expected_size is not None and written != expected_size:
            raise OSError("Microphone recording download was incomplete")
        if len(prefix) < 12 or prefix[:4] != b"RIFF" or prefix[8:12] != b"WAVE":
            raise OSError("Downloaded microphone recording is not a WAV file")
        return f"Microphone recording fetched ({written} bytes)\nMEDIA:{_register_media_temp(temp_path)}"
    except requests.exceptions.RequestException:
        # requests exception text embeds the bridge host:port; tool responses
        # must not expose device connection details (AGENTS.md convention).
        if temp_path:
            with contextlib.suppress(OSError):
                os.unlink(temp_path)
        return json.dumps({"error": "Could not download microphone recording from the bridge"})
    except Exception as e:  # noqa: BLE001 -- boundary: cleanup then safe message
        if temp_path:
            with contextlib.suppress(OSError):
                os.unlink(temp_path)
        return json.dumps({"error": _safe_error(e)})


@_tool
def android_read_widgets() -> str:
    """
    Read home screen widgets (weather, calendar, tasks, etc.) without
    opening apps. Goes to home screen first, then reads widget content.
    """
    data = _get("/widgets")
    return json.dumps(data)


@_tool
def android_find_nodes(
    text: str | None = None,
    class_name: str | None = None,
    clickable: bool | None = None,
    limit: int = 20,
) -> str:
    """
    Search the current screen for nodes matching criteria.
    Returns matching nodes without dumping the full accessibility tree.
    Faster than android_read_screen when looking for specific elements.
    """
    payload = {"limit": limit}
    if text:
        payload["text"] = text
    if class_name:
        payload["className"] = class_name
    if clickable is not None:
        payload["clickable"] = clickable
    data = _post("/find_nodes", payload)
    return json.dumps(data)


@_tool
def android_diff_screen(previous_hash: str) -> str:
    """
    Compare the current screen state against a previous hash.
    Returns whether the screen changed and the new hash.
    Use with android_screen_hash() for efficient change detection.
    """
    data = _post("/diff_screen", {"previousHash": previous_hash})
    return json.dumps(data)


@_tool
def android_pinch(x: int, y: int, scale: float = 1.5, duration: int = 300) -> str:
    """
    Perform a pinch gesture at coordinates (x, y).
    scale > 1.0 zooms in, scale < 1.0 zooms out.
    Useful for maps and photo galleries.
    """
    data = _post("/pinch", {"x": x, "y": y, "scale": scale, "duration": duration})
    return json.dumps(data)


@_tool
def android_media(action: str) -> str:
    """
    Control media playback on the phone. More reliable than tapping media app UI.
    Actions: play, pause, toggle (play/pause), next, previous.
    """
    data = _post("/media", {"action": action})
    return json.dumps(data)


@_tool
def android_search_contacts(query: str, limit: int = 20) -> str:
    """
    Search the phone's contacts by name. Returns name and phone numbers.
    Useful for finding numbers to call or send SMS to.
    """
    data = _get(f"/contacts?query={quote(query)}&limit={limit}")
    return json.dumps(data)


@_tool
def android_send_intent(
    action: str,
    data_uri: str | None = None,
    extras: dict | None = None,
    package: str | None = None,
) -> str:
    """
    Send an Android intent to start an activity. Opens up deep linking and
    app-specific APIs.

    Blocked for safety, before the intent is built: every android.settings.* and
    android.provider.action.* action, package install/uninstall, factory
    reset/shutdown, direct CALL, the intent, market, tel, sms, smsto, mms and
    mmsto URI schemes, and personal content:// providers (settings, sms, mms,
    call_log, telephony, contacts). To change a setting, open the app and tap
    through it: android_open_app("com.android.settings") then
    android_tap_text(...).

    Example: android_send_intent("android.intent.action.VIEW", "https://example.com")
    """
    payload = {"action": action}
    if data_uri:
        payload["dataUri"] = data_uri
    if extras:
        payload["extras"] = extras
    if package:
        payload["packageOverride"] = package
    data = _post("/intent", payload)
    return json.dumps(data)


@_tool
def android_broadcast(action: str, extras: dict | None = None) -> str:
    """
    Send an Android broadcast intent. Useful for triggering system events
    or app-specific receivers.
    """
    payload = {"action": action}
    if extras:
        payload["extras"] = extras
    data = _post("/broadcast", payload)
    return json.dumps(data)


# Finding #10: cache the detection in-process. A gateway lives for days and
# the public IP rarely changes; every android_setup must not cost up to 9 s
# of third-party calls again.
_public_ip_cache: str | None = None


def _get_public_ip() -> str:
    """Detect this server's public IP address."""
    global _public_ip_cache
    if _public_ip_cache is not None:
        return _public_ip_cache
    for service in [
        "https://api.ipify.org",
        "https://ifconfig.me/ip",
        "https://icanhazip.com",
    ]:
        try:
            r = requests.get(service, timeout=3)
            if r.status_code == 200:
                _public_ip_cache = r.text.strip()
                return _public_ip_cache
        except Exception:  # noqa: BLE001 -- try the next echo service
            continue
    # Fallback: hostname
    import socket

    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:  # noqa: BLE001 -- unresolvable name gets a placeholder
        return "<your-server-ip>"


# Shown when a TLS relay has no hostname to print. Certificates are issued for DNS
# names — Let's Encrypt will not issue one for a bare IP — so an IP address in a
# wss:// URL fails the phone's hostname check and the handshake never completes.
_RELAY_TLS_HOST_NOTE = (
    "the relay is serving TLS, so the phone checks this address against the "
    "certificate. Certificates are issued for DNS names, not IPs, so this "
    "handshake will fail unless the certificate covers the address above. Set "
    "ANDROID_RELAY_PUBLIC_HOST to the name the certificate covers and re-run "
    "android_setup."
)


def _host_is_an_ip_literal(host: str) -> bool:
    """True when *host* is an IP address rather than a name a certificate can cover."""
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def _relay_public_host(fallback: Callable[[], str]) -> str:
    """The host to print in the address the phone is told to dial (review F24).

    `ANDROID_RELAY_PUBLIC_HOST` is the name the TLS certificate covers. It does not
    change where the relay binds — that stays `ANDROID_RELAY_HOST` — only what
    setup prints, because the phone verifies the certificate against whatever it
    dialed and a detected public IP is almost never in the certificate's SANs.

    *fallback* is a callable, not a value (review F39): it is `_get_public_ip()`,
    three external HTTPS calls at 3 s each plus a DNS lookup. Taking it eagerly meant
    the caller had to decide whether to pay for detection *before* knowing whether
    the answer would be used, and the way it avoided paying was to read
    `ANDROID_RELAY_PUBLIC_HOST` itself — so the variable was read in two places that
    had to agree, and a third time in `_relay_address_note`. One read, here, and the
    fallback runs only if that read comes back empty.
    """
    return _env("ANDROID_RELAY_PUBLIC_HOST") or fallback()


def _relay_address_note(tls: bool, host: str) -> str | None:
    """The warning that goes with a TLS address that is still an IP, or None.

    Keyed on the address, not on which variable produced it (review F39): an
    operator who sets `ANDROID_RELAY_PUBLIC_HOST` to a bare IP needs this warning
    just as much as one who left it unset, and the previous check silently dropped
    it for them.
    """
    if not tls or not _host_is_an_ip_literal(host):
        return None
    return _RELAY_TLS_HOST_NOTE


def _relay_bind_note(public_host: str) -> str | None:
    """The localhost-bind warning (finding #5), or None.

    The relay binds `ANDROID_RELAY_HOST` (default localhost) but setup tells
    the user to connect the phone to the *public* host. A localhost-bound
    relay is unreachable at that address without a proxy or port-forward —
    say so instead of letting first-run remote setup fail as documented.
    """
    bind_host = (_env("ANDROID_RELAY_HOST") or "localhost").strip().lower()
    public = public_host.strip().lower()
    loopback = {"localhost", "127.0.0.1", "::1", "[::1]"}
    if bind_host in loopback and public not in loopback:
        return (
            "The relay binds localhost-only, so the phone cannot reach "
            f"{public_host} directly: use a proxy/port-forward, or set "
            "ANDROID_RELAY_HOST to a reachable interface (with TLS via "
            "ANDROID_RELAY_CERT/ANDROID_RELAY_KEY for non-localhost)."
        )
    return None


def _relay_server_address(host: str, port: int, tls: bool) -> str:
    """The server address `android_setup` tells the user to type into the app.

    TRANS-1: it used to be a bare ``host:port``. The app's `RelayUrl` honours an
    explicit scheme and otherwise dials cleartext `ws://`, while the relay only
    terminates TLS when `ANDROID_RELAY_CERT`/`ANDROID_RELAY_KEY` are set — so a
    bare address either fails the handshake (TLS relay) or connects in plaintext
    to a public host and draws the app's red injection warning. Setup knows which
    transport it just started, so it prints the matching scheme and the address
    the user types is the address that works.
    """
    return f"{'wss' if tls else 'ws'}://{host}:{port}"


def android_setup(pairing_code: str) -> str:
    """
    Start the Android bridge relay and configure the pairing code.
    The relay runs on this server and waits for the phone to connect via WebSocket.

    The user needs to:
    1. Open the Hermes Bridge app on their phone
    2. Enter this server's public IP and the pairing code
    3. The phone connects to the relay automatically

    Call this when the user provides their pairing code from the Hermes Bridge app.
    Example: android_setup("K7V3NP")
    """
    rejection = _pairing_code_error(pairing_code)
    if rejection is not None:
        # PY-1: the code is written into ~/.hermes/.env, which is parsed as
        # key=value lines. An unvalidated value can inject extra keys — a newline
        # plus ANDROID_BRIDGE_URL=http://attacker:8766 re-points every later tool
        # call at an attacker host with the real Bearer token attached.
        return json.dumps(
            {"status": "error", "message": f"Invalid pairing code: {rejection}"}
        )
    try:
        port = _relay_port()
        # Persisting the port is for a fresh install. When the user already set
        # ANDROID_RELAY_PORT, writing it back is at best a no-op and at worst
        # clobbers their value with a default (F5: _relay_port() used to read
        # os.environ only, so a .env-only 9000 was overwritten with 8766).
        port_already_set = _env("ANDROID_RELAY_PORT") is not None
        # F34/F39: `_get_public_ip()` is three external HTTPS calls at 3 s each
        # plus a DNS fallback, and when the operator has named the host — which is
        # what ANDROID_RELAY_PUBLIC_HOST is for — every one of those answers is
        # thrown away. It is passed as a callable so it runs only when needed, and
        # the variable is read exactly once, inside `_relay_public_host`. Skipping
        # the detection also stops setup handing this gateway's address to a
        # third-party IP-echo service when nothing needs it.
        public_host = _relay_public_host(_get_public_ip)

        # Save config to ~/.hermes/.env. The scheme follows the transport the
        # relay is about to serve (F19): with a certificate configured its whole
        # site is TLS, so http://localhost would fail every tool call.
        tls = _relay_tls_enabled()
        relay_url = _relay_bridge_url(port, tls)
        try:
            from hermes_cli.config import save_env_value

            save_env_value("ANDROID_BRIDGE_URL", relay_url)
            save_env_value("ANDROID_BRIDGE_TOKEN", pairing_code)
            if not port_already_set:
                save_env_value("ANDROID_RELAY_PORT", str(port))
        except ImportError:
            from pathlib import Path

            env_path = Path(_hermes_home()) / ".env"
            env_path.parent.mkdir(parents=True, exist_ok=True)
            values = {
                "ANDROID_BRIDGE_URL": relay_url,
                "ANDROID_BRIDGE_TOKEN": pairing_code,
            }
            if not port_already_set:
                values["ANDROID_RELAY_PORT"] = str(port)
            _update_env_values(env_path, values)

        # Update current process env
        os.environ["ANDROID_BRIDGE_URL"] = relay_url
        os.environ["ANDROID_BRIDGE_TOKEN"] = pairing_code

        # Start the relay server
        try:
            from tools.android_relay import (
                is_phone_connected,
                set_pairing_code,
                start_relay,
            )

            # AUTH-1: start_relay() is a no-op while a relay thread is alive, so a
            # rotated code would never reach the running relay. Push it explicitly:
            # this also closes phone sessions authenticated with the previous code.
            set_pairing_code(pairing_code)
            start_relay(pairing_code=pairing_code, port=port)

            # Check if phone is already connected
            time.sleep(1)
            phone_connected = is_phone_connected()

            server_address = _relay_server_address(public_host, port, tls)
            address_note = _relay_address_note(tls, public_host)
            # Finding #5: a localhost-bound relay is unreachable at a
            # public address. This goes to the human instructions only —
            # server_address_note stays the TLS key its tests pin.
            bind_note = _relay_bind_note(public_host)

            if phone_connected:
                payload = {
                    "status": "ok",
                    "message": "Phone is connected and ready!",
                    "phone_connected": True,
                    "server_address": server_address,
                }
            else:
                # Finding #39: the code was just read from the app by the
                # user — echoing it back bounces the credential through the
                # agent transcript. Point at the app instead.
                instructions = (
                    "Open the Hermes Bridge app on your phone and enter:\n"
                    f"  Server: {server_address}\n"
                    "  Pairing code: the code shown in the Hermes Bridge app\n"
                    "Then tap Connect."
                )
                notes = " ".join(
                    note for note in (address_note, bind_note) if note
                )
                if notes:
                    instructions = f"{instructions}\nNote: {notes}"
                payload = {
                    "status": "ok",
                    "message": "Relay is running. Now tell the user to connect their phone.",
                    "phone_connected": False,
                    "server_address": server_address,
                    "user_instructions": instructions,
                }
            if address_note:
                payload["server_address_note"] = address_note
            return json.dumps(payload)
        except ImportError:
            return json.dumps(
                {
                    "status": "error",
                    "message": "android_relay module not found. Make sure hermes-android is installed.",
                }
            )

    except Exception as e:
        logger.exception("android tool android_setup failed")
        return json.dumps({"status": "error", "message": _safe_error(e)})


# ── Pairing-code validation (PY-1) ───────────────────────────────────────────
#
# Codes are generated on the phone by PairingManager.regenerateCode(): 6
# characters from "ABCDEFGHJKLMNPQRSTUVWXYZ23456789" (no 0/O/1/I). The upper
# bound here is generous so a future longer code still works; the charset is what
# makes .env injection impossible.
_PAIRING_CODE_RE = re.compile(r"[A-HJ-NP-Z2-9]{6,32}")
_ENV_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _pairing_code_error(pairing_code) -> str | None:
    """Return why *pairing_code* is unusable, or None when it is.

    Never echoes the value: it is a credential that grants full device control.
    """
    if not isinstance(pairing_code, str):
        return "pairing_code must be a string"
    if "\n" in pairing_code or "\r" in pairing_code:
        return "pairing_code must not contain line breaks"
    if not _PAIRING_CODE_RE.fullmatch(pairing_code):
        return (
            "pairing_code must be 6-32 characters from A-Z (without I and O) and "
            "2-9 — exactly the code shown in the Hermes Bridge app"
        )
    return None


def _update_env_file(env_path, key: str, value: str):
    """Simple .env file updater (fallback when hermes_cli.config not available).

    Hardened for PY-1:
      * a value containing CR or LF is refused — defence in depth behind
        _pairing_code_error(), so the guarantee does not depend on every caller
        validating first;
      * the key must be a bare NAME, so a crafted key cannot terminate the line;
      * the write is atomic and 0600 from creation (mkstemp + os.replace) rather
        than write-then-chmod, so the token is never world-readable in a window
        and a pre-existing loose file mode is not inherited.
    """
    # Finding #40: read once, apply all keys, write atomically. Three
    # sequential read-modify-writes could interleave with a concurrent setup
    # and crash mid-write leaving URL/token/port inconsistent.
    _update_env_values(env_path, {key: value})


def _update_env_values(env_path, values: dict) -> None:
    """Apply all of *values* to the .env file in one atomic write."""
    texts = {}
    for key, value in values.items():
        if not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key):
            raise ValueError("invalid .env key")
        text = "" if value is None else str(value)
        if "\n" in text or "\r" in text:
            raise ValueError(f"refusing to write a multi-line value for {key}")
        texts[key] = text

    lines = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8", errors="replace").splitlines(True)
    remaining = dict(texts)
    for i, line in enumerate(lines):
        stripped = line.strip()
        for key, text in list(remaining.items()):
            if stripped.startswith(f"{key}="):
                lines[i] = f"{key}={text}\n"
                del remaining[key]
                break
    if remaining:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        for key, text in remaining.items():
            lines.append(f"{key}={text}\n")

    fd, tmp_name = tempfile.mkstemp(
        dir=str(env_path.parent), prefix=f".{env_path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("".join(lines))
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, env_path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
            pass
        raise


# ── Schema definitions ─────────────────────────────────────────────────────────

_SCHEMAS = {
    "android_ping": {
        "name": "android_ping",
        "description": "Check if the Android bridge is reachable. Call this first before any other android_ tools.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_read_screen": {
        "name": "android_read_screen",
        "description": "Get the accessibility tree of the current Android screen. Returns visible app UI nodes with text, class names, node IDs, and interactability. System UI (status bar, nav bar) is excluded by default; set include_system_ui=true to include it. Use this to understand what's on screen before tapping.",
        "parameters": {
            "type": "object",
            "properties": {
                "include_bounds": {
                    "type": "boolean",
                    "description": "Include pixel coordinates for each node. Default false.",
                    "default": False,
                },
                "include_system_ui": {
                    "type": "boolean",
                    "description": "Include System UI nodes (status bar, navigation bar). Default false (excluded) to save tokens. Use android_press_key for back/home/recents.",
                    "default": False,
                }
            },
            "required": [],
        },
    },
    "android_tap": {
        "name": "android_tap",
        "description": "Tap a UI element by node_id (preferred) or by screen coordinates (x, y). Always prefer node_id over coordinates — it's more reliable. Get node_ids from android_read_screen.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "X coordinate in pixels"},
                "y": {"type": "integer", "description": "Y coordinate in pixels"},
                "node_id": {
                    "type": "string",
                    "description": "Accessibility node ID from android_read_screen",
                },
            },
            "required": [],
        },
    },
    "android_tap_text": {
        "name": "android_tap_text",
        "description": "Tap the first visible UI element matching the given text. Useful when you see text on screen and want to tap it without needing node IDs.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to find and tap"},
                "exact": {
                    "type": "boolean",
                    "description": "Exact match (true) or contains match (false, default)",
                    "default": False,
                },
            },
            "required": ["text"],
        },
    },
    "android_type": {
        "name": "android_type",
        "description": "Type text into the currently focused input field. Tap the field first using android_tap or android_tap_text.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to type"},
                "clear_first": {
                    "type": "boolean",
                    "description": "Clear existing content before typing",
                    "default": False,
                },
            },
            "required": ["text"],
        },
    },
    "android_swipe": {
        "name": "android_swipe",
        "description": "Perform a swipe gesture on screen.",
        "parameters": {
            "type": "object",
            "properties": {
                "direction": {
                    "type": "string",
                    "enum": ["up", "down", "left", "right"],
                },
                "distance": {
                    "type": "string",
                    "enum": ["short", "medium", "long"],
                    "default": "medium",
                },
            },
            "required": ["direction"],
        },
    },
    "android_open_app": {
        "name": "android_open_app",
        "description": "Launch an Android app by its package name. Use android_get_apps to find package names.",
        "parameters": {
            "type": "object",
            "properties": {
                "package": {
                    "type": "string",
                    "description": "App package name e.g. com.ubercab",
                },
            },
            "required": ["package"],
        },
    },
    "android_press_key": {
        "name": "android_press_key",
        "description": "Press a hardware or software key.",
        "parameters": {
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "enum": [
                        "back",
                        "home",
                        "recents",
                        "power",
                        "notifications",
                        "quick_settings",
                        "lock_screen",
                        "take_screenshot",
                        "wake",
                    ],
                }
            },
            "required": ["key"],
        },
    },
    "android_screenshot": {
        "name": "android_screenshot",
        "description": "Take a screenshot of the current Android screen. Returns base64 PNG. Do NOT use this to find UI elements — call android_read_screen or android_find_nodes first to get exact element text and node IDs. Use screenshots only to show the user the screen, verify visual layout, or when the screen uses canvas/game rendering that the accessibility tree cannot read.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_scroll": {
        "name": "android_scroll",
        "description": "Scroll the screen or a specific scrollable element.",
        "parameters": {
            "type": "object",
            "properties": {
                "direction": {
                    "type": "string",
                    "enum": ["up", "down", "left", "right"],
                },
                "node_id": {
                    "type": "string",
                    "description": "Node ID of scrollable container (optional, defaults to screen scroll)",
                },
            },
            "required": ["direction"],
        },
    },
    "android_wait": {
        "name": "android_wait",
        "description": "Wait for a UI element to appear on screen. Use after actions that trigger loading or navigation.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Wait for element with this text",
                },
                "class_name": {
                    "type": "string",
                    "description": "Wait for element of this class",
                },
                "timeout_ms": {
                    "type": "integer",
                    "description": "Max wait time in milliseconds",
                    "default": 5000,
                },
            },
            "required": [],
        },
    },
    "android_get_apps": {
        "name": "android_get_apps",
        "description": "List all installed apps on the Android device with their package names and display labels.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_current_app": {
        "name": "android_current_app",
        "description": "Get the package name and activity name of the currently active (foreground) Android app.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_setup": {
        "name": "android_setup",
        "description": "Start the Android bridge relay and set the pairing code. Call this when the user wants to connect their phone. The relay runs on this server — the phone connects to it remotely via WebSocket. Only needs the pairing code shown in the Hermes Bridge app on the phone.",
        "parameters": {
            "type": "object",
            "properties": {
                "pairing_code": {
                    "type": "string",
                    "description": "Pairing code shown in the Hermes Bridge app on the phone (A-Z without I/O, and 2-9; 12 characters on new installs, older 6-character codes still work)",
                    "pattern": "^[A-HJ-NP-Z2-9]{6,32}$",
                },
            },
            "required": ["pairing_code"],
        },
    },
    "android_clipboard_read": {
        "name": "android_clipboard_read",
        "description": "Read the current text content of the Android device clipboard. Returns the clipboard text or empty string if clipboard is empty.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_clipboard_write": {
        "name": "android_clipboard_write",
        "description": "Write text to the Android device clipboard. Useful for pasting into input fields or sharing text between apps.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Text to copy to the clipboard",
                },
            },
            "required": ["text"],
        },
    },
    "android_notifications": {
        "name": "android_notifications",
        "description": "Read recent notifications from the Android device. Requires notification listener permission. Returns notifications with package name, title, text, and timestamp.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max number of notifications to return (default 50)",
                    "default": 50,
                },
                "since": {
                    "type": "integer",
                    "description": "Only return notifications after this Unix timestamp in milliseconds (default 0 = all)",
                    "default": 0,
                },
                "include_removed": {
                    "type": "boolean",
                    "description": "Include notifications the user has dismissed/cleared (default false). Opt-in because cleared notifications may contain content the user has already acted on.",
                    "default": False,
                },
            },
            "required": [],
        },
    },
    "android_long_press": {
        "name": "android_long_press",
        "description": "Long press a UI element to trigger context menus, text selection, or widget moving. Supports coordinates or node_id.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "X coordinate in pixels"},
                "y": {"type": "integer", "description": "Y coordinate in pixels"},
                "node_id": {
                    "type": "string",
                    "description": "Accessibility node ID from android_read_screen",
                },
                "duration": {
                    "type": "integer",
                    "description": "Press duration in milliseconds (default 500)",
                    "default": 500,
                },
            },
            "required": [],
        },
    },
    "android_drag": {
        "name": "android_drag",
        "description": "Drag from one point to another. Useful for rearranging apps, pulling notification shade, map pin dragging, and scrollable content.",
        "parameters": {
            "type": "object",
            "properties": {
                "start_x": {"type": "integer", "description": "Start X coordinate"},
                "start_y": {"type": "integer", "description": "Start Y coordinate"},
                "end_x": {"type": "integer", "description": "End X coordinate"},
                "end_y": {"type": "integer", "description": "End Y coordinate"},
                "duration": {
                    "type": "integer",
                    "description": "Drag duration in milliseconds (default 500)",
                    "default": 500,
                },
            },
            "required": ["start_x", "start_y", "end_x", "end_y"],
        },
    },
    "android_describe_node": {
        "name": "android_describe_node",
        "description": "Get detailed properties of a specific UI node. Returns all properties including checked state, hint text, bounds, child count, viewIdResourceName, etc.",
        "parameters": {
            "type": "object",
            "properties": {
                "node_id": {
                    "type": "string",
                    "description": "Accessibility node ID from android_read_screen",
                },
            },
            "required": ["node_id"],
        },
    },
    "android_screen_hash": {
        "name": "android_screen_hash",
        "description": "Get a lightweight hash of the current screen content. Use for change detection in polling loops instead of repeatedly calling android_read_screen.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_macro": {
        "name": "android_macro",
        "description": "Execute a sequence of android tool calls in order. Each step is a dict with 'tool' and 'args'. Stops on first failure. Use for automating repeated multi-step workflows.",
        "parameters": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "tool": {
                                "type": "string",
                                "description": "Tool name e.g. android_tap",
                            },
                            "args": {
                                "type": "object",
                                "description": "Arguments for the tool",
                            },
                        },
                        "required": ["tool"],
                    },
                    "description": "Ordered list of tool calls to execute",
                },
                "name": {
                    "type": "string",
                    "description": "Name for this macro (for logging)",
                    "default": "unnamed",
                },
                "step_delay_ms": {
                    "type": "integer",
                    "description": "Delay between steps in milliseconds (default 500)",
                    "default": 500,
                },
                "macro_timeout_ms": {
                    "type": "integer",
                    "description": "Total wall-clock budget in milliseconds (default 300000)",
                    "default": 300000,
                },
                "max_steps": {
                    "type": "integer",
                    "description": "Maximum number of steps (default 20)",
                    "default": 20,
                },
            },
            "required": ["steps"],
        },
    },
    "android_location": {
        "name": "android_location",
        "description": "Get the phone's current GPS location. Returns latitude, longitude, accuracy, and provider. Requires location services enabled.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_send_sms": {
        "name": "android_send_sms",
        "description": "Send an SMS message directly without navigating the messaging app. Requires SMS permission. Call it once and read the status: 'sent' confirmed every segment; 'failed' means every segment reported and none succeeded, so nothing went out and a retry is safe; 'partially_sent' and 'queued_unconfirmed' mean the recipient already has some or all of it, so resending would deliver it twice. Only 'failed' is safe to retry.",
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Phone number to send SMS to"},
                "body": {"type": "string", "description": "SMS message text"},
            },
            "required": ["to", "body"],
        },
    },
    "android_call": {
        "name": "android_call",
        "description": "Initiate a phone call. Opens the phone call UI on the device.",
        "parameters": {
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "Phone number to call"},
            },
            "required": ["number"],
        },
    },
    "android_speak": {
        "name": "android_speak",
        "description": "Speak text aloud through the phone speaker using text-to-speech. Useful for voice feedback, reading messages aloud, or agent personality.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to speak aloud"},
                "flush": {
                    "type": "boolean",
                    "description": "Interrupt current speech and speak immediately (default false)",
                    "default": False,
                },
            },
            "required": ["text"],
        },
    },
    "android_speak_stop": {
        "name": "android_speak_stop",
        "description": "Stop any ongoing text-to-speech playback on the phone.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_events": {
        "name": "android_events",
        "description": "Read recent accessibility events (clicks, text changes, window transitions, scrolls) from the phone. Real-time UI change detection. Capture is off by default — call android_event_stream(True) first, otherwise this returns an empty list with streaming=false. Password-field text is redacted on the device.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max events to return (default 50)",
                    "default": 50,
                },
                "since": {
                    "type": "integer",
                    "description": "Only events after this Unix timestamp in ms (default 0 = all)",
                    "default": 0,
                },
            },
            "required": [],
        },
    },
    "android_event_stream": {
        "name": "android_event_stream",
        "description": "Enable/disable accessibility event streaming — this is what actually starts and stops collection on the device. When enabled, events are captured for retrieval via android_events; disabling stops collection and clears the buffer. Leave it off unless you need the event stream.",
        "parameters": {
            "type": "object",
            "properties": {
                "enabled": {
                    "type": "boolean",
                    "description": "Enable (true) or disable (false) event streaming",
                    "default": True,
                },
            },
            "required": [],
        },
    },
    "android_screen_record": {
        "name": "android_screen_record",
        "description": "Record a short video clip of the Android screen (default 5 seconds). Returns MP4 video file. Useful for animated UIs, debugging, and demos.",
        "parameters": {
            "type": "object",
            "properties": {
                "duration_ms": {
                    "type": "integer",
                    "description": "Recording duration in milliseconds (default 5000)",
                    "default": 5000,
                },
            },
            "required": [],
        },
    },
    "android_mic_record": {
        "name": "android_mic_record",
        "description": "Start a 16 kHz mono WAV microphone recording on the Android device.",
        "parameters": {
            "type": "object",
            "properties": {
                "duration": {
                    "type": "integer",
                    "description": "Seconds to record (0 records until android_mic_stop, capped at 1800; maximum 1800)",
                    "minimum": 0,
                    "maximum": 1800,
                    "default": 0,
                },
            },
            "required": [],
        },
    },
    "android_mic_stop": {
        "name": "android_mic_stop",
        "description": "Stop the active microphone recording and finalize its WAV file.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_mic_status": {
        "name": "android_mic_status",
        "description": "Get microphone recorder state and latest completed WAV metadata.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_mic_fetch": {
        "name": "android_mic_fetch",
        "description": "Download the latest or named microphone WAV as a local MEDIA file.",
        "parameters": {
            "type": "object",
            "properties": {
                "remote_path": {
                    "type": "string",
                    "description": "Optional WAV filename returned by android_mic_status; paths are rejected",
                    "default": "",
                },
            },
            "required": [],
        },
    },

    "android_read_widgets": {
        "name": "android_read_widgets",
        "description": "Read home screen widgets (weather, calendar, tasks, etc.). Goes to home screen and reads widget content without opening apps.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "android_find_nodes": {
        "name": "android_find_nodes",
        "description": "Search the current screen for UI nodes matching text, class name, or clickability. Returns matching nodes without dumping the full tree. Faster than android_read_screen for finding specific elements.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Text to search for (case-insensitive contains match)",
                },
                "class_name": {
                    "type": "string",
                    "description": "Android class name to filter by (e.g. android.widget.Button)",
                },
                "clickable": {
                    "type": "boolean",
                    "description": "Filter by clickability",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max results to return (default 20)",
                    "default": 20,
                },
            },
            "required": [],
        },
    },
    "android_diff_screen": {
        "name": "android_diff_screen",
        "description": "Compare current screen against a previous hash. Returns changed status and new hash. Use with android_screen_hash for efficient polling.",
        "parameters": {
            "type": "object",
            "properties": {
                "previous_hash": {
                    "type": "string",
                    "description": "Previous screen hash from android_screen_hash()",
                },
            },
            "required": ["previous_hash"],
        },
    },
    "android_pinch": {
        "name": "android_pinch",
        "description": "Pinch gesture at a point. scale > 1.0 zooms in, scale < 1.0 zooms out. Use for maps and photo galleries.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Center X coordinate"},
                "y": {"type": "integer", "description": "Center Y coordinate"},
                "scale": {
                    "type": "number",
                    "description": "Zoom scale factor (>1 zoom in, <1 zoom out, default 1.5)",
                    "default": 1.5,
                },
                "duration": {
                    "type": "integer",
                    "description": "Gesture duration in ms (default 300)",
                    "default": 300,
                },
            },
            "required": ["x", "y"],
        },
    },
    "android_media": {
        "name": "android_media",
        "description": "Control media playback (play, pause, toggle, next, previous). Works system-wide without opening media apps.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["play", "pause", "toggle", "next", "previous"],
                    "description": "Media action",
                },
            },
            "required": ["action"],
        },
    },
    "android_search_contacts": {
        "name": "android_search_contacts",
        "description": "Search phone contacts by name. Returns contact names and phone numbers. Use before android_call or android_send_sms.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Name to search for"},
                "limit": {
                    "type": "integer",
                    "description": "Max results (default 20)",
                    "default": 20,
                },
            },
            "required": ["query"],
        },
    },
    "android_send_intent": {
        "name": "android_send_intent",
        "description": "Send an Android intent to start an activity. Enables deep linking and app-specific APIs. Refused for safety: every android.settings.* and android.provider.action.* action, package install/uninstall, factory reset/shutdown, direct CALL, the intent://, market://, tel:, sms:, smsto:, mms: and mmsto: URI schemes, and personal content:// providers (settings, sms, mms, call_log, telephony, contacts). Use android_call / android_send_sms for telephony; for settings, use android_open_app(\"com.android.settings\") and tap through the UI.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "Intent action e.g. android.intent.action.VIEW",
                },
                "data_uri": {
                    "type": "string",
                    "description": "Optional data URI e.g. https://example.com",
                },
                "extras": {
                    "type": "object",
                    "description": "Optional string extras as key-value pairs",
                },
                "package": {
                    "type": "string",
                    "description": "Optional target package name",
                },
            },
            "required": ["action"],
        },
    },
    "android_broadcast": {
        "name": "android_broadcast",
        "description": "Send an Android broadcast intent. Triggers system events or app-specific receivers.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "Broadcast action e.g. com.example.app.CUSTOM_EVENT (protected system broadcasts are rejected by Android)",
                },
                "extras": {
                    "type": "object",
                    "description": "Optional string extras as key-value pairs",
                },
            },
            "required": ["action"],
        },
    },
}

# ── Tool handlers map ──────────────────────────────────────────────────────────

_HANDLERS = {
    "android_ping": lambda args, **kw: _call_handler("android_ping", android_ping, args, kw),
    "android_read_screen": lambda args, **kw: _call_handler("android_read_screen", android_read_screen, args, kw),
    "android_tap": lambda args, **kw: _call_handler("android_tap", android_tap, args, kw),
    "android_tap_text": lambda args, **kw: _call_handler("android_tap_text", android_tap_text, args, kw),
    "android_type": lambda args, **kw: _call_handler("android_type", android_type, args, kw),
    "android_swipe": lambda args, **kw: _call_handler("android_swipe", android_swipe, args, kw),
    "android_open_app": lambda args, **kw: _call_handler("android_open_app", android_open_app, args, kw),
    "android_press_key": lambda args, **kw: _call_handler("android_press_key", android_press_key, args, kw),
    "android_screenshot": lambda args, **kw: _call_handler("android_screenshot", android_screenshot, args, kw),
    "android_scroll": lambda args, **kw: _call_handler("android_scroll", android_scroll, args, kw),
    "android_wait": lambda args, **kw: _call_handler("android_wait", android_wait, args, kw),
    "android_get_apps": lambda args, **kw: _call_handler("android_get_apps", android_get_apps, args, kw),
    "android_current_app": lambda args, **kw: _call_handler("android_current_app", android_current_app, args, kw),
    "android_setup": lambda args, **kw: _call_handler("android_setup", android_setup, args, kw),
    "android_clipboard_read": lambda args, **kw: _call_handler("android_clipboard_read", android_clipboard_read, args, kw),
    "android_clipboard_write": lambda args, **kw: _call_handler("android_clipboard_write", android_clipboard_write, args, kw),
    "android_notifications": lambda args, **kw: _call_handler("android_notifications", android_notifications, args, kw),
    "android_long_press": lambda args, **kw: _call_handler("android_long_press", android_long_press, args, kw),
    "android_drag": lambda args, **kw: _call_handler("android_drag", android_drag, args, kw),
    "android_describe_node": lambda args, **kw: _call_handler("android_describe_node", android_describe_node, args, kw),
    "android_screen_hash": lambda args, **kw: _call_handler("android_screen_hash", android_screen_hash, args, kw),
    "android_macro": lambda args, **kw: _call_handler("android_macro", android_macro, args, kw),
    "android_location": lambda args, **kw: _call_handler("android_location", android_location, args, kw),
    "android_send_sms": lambda args, **kw: _call_handler("android_send_sms", android_send_sms, args, kw),
    "android_call": lambda args, **kw: _call_handler("android_call", android_call, args, kw),
    "android_speak": lambda args, **kw: _call_handler("android_speak", android_speak, args, kw),
    "android_speak_stop": lambda args, **kw: _call_handler("android_speak_stop", android_speak_stop, args, kw),
    "android_events": lambda args, **kw: _call_handler("android_events", android_events, args, kw),
    "android_event_stream": lambda args, **kw: _call_handler("android_event_stream", android_event_stream, args, kw),
    "android_screen_record": lambda args, **kw: _call_handler("android_screen_record", android_screen_record, args, kw),
    "android_mic_record": lambda args, **kw: _call_handler("android_mic_record", android_mic_record, args, kw),
    "android_mic_stop": lambda args, **kw: _call_handler("android_mic_stop", android_mic_stop, args, kw),
    "android_mic_status": lambda args, **kw: _call_handler("android_mic_status", android_mic_status, args, kw),
    "android_mic_fetch": lambda args, **kw: _call_handler("android_mic_fetch", android_mic_fetch, args, kw),
    "android_read_widgets": lambda args, **kw: _call_handler("android_read_widgets", android_read_widgets, args, kw),
    "android_find_nodes": lambda args, **kw: _call_handler("android_find_nodes", android_find_nodes, args, kw),
    "android_diff_screen": lambda args, **kw: _call_handler("android_diff_screen", android_diff_screen, args, kw),
    "android_pinch": lambda args, **kw: _call_handler("android_pinch", android_pinch, args, kw),
    "android_media": lambda args, **kw: _call_handler("android_media", android_media, args, kw),
    "android_search_contacts": lambda args, **kw: _call_handler("android_search_contacts", android_search_contacts, args, kw),
    "android_send_intent": lambda args, **kw: _call_handler("android_send_intent", android_send_intent, args, kw),
    "android_broadcast": lambda args, **kw: _call_handler("android_broadcast", android_broadcast, args, kw),
}

# ── Registry registration ──────────────────────────────────────────────────────

try:
    from tools.registry import registry

    for tool_name, schema in _SCHEMAS.items():
        registry.register(
            name=tool_name,
            toolset="android",
            schema=schema,
            handler=_HANDLERS[tool_name],
            # android_setup must work without a bridge connection (it creates the connection)
            check_fn=(lambda: True)
            if tool_name == "android_setup"
            else _check_requirements,
            requires_env=[],  # ANDROID_BRIDGE_URL has a default
        )
except ImportError:
    # Running outside hermes-agent context (e.g. tests)
    pass
