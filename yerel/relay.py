"""Yalnız ekran okuma ve dokunma yollarını açan yerel relay. Kod kod.txt içinde."""
import os, pathlib, signal, sys, threading
H = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(H.parent))
os.environ["HERMES_HOME"] = str(H)  # ~/.hermes okunmasın
from tools import android_relay as r
from aiohttp import web
IZIN = {"/ping", "/screen", "/screenshot", "/apps", "/current_app", "/battery", "/tap", "/tap_text",
        "/type", "/swipe", "/open_app", "/press_key", "/scroll", "/wait", "/find_nodes", "/open_url"}
for p in list(r._ROUTES):
    if p not in IZIN:
        del r._ROUTES[p]

# /open_url yalnız https://www.tiktok.com/ ve https://vm.tiktok.com/ bağlantılarını
# TikTok uygulamasına açar. Tablet köprüsü 0.6.0'da /open_url yolu henüz yok;
# bu yüzden istek sabit paketle mevcut /intent yoluna çevrilir. URL doğrulanmadan
# hiçbir şey telefona gitmez; başka alan adı veya genel bağlantı açma izni verilmez.
TIKTOK_URL_PREFIXES = ("https://www.tiktok.com/", "https://vm.tiktok.com/")
TIKTOK_PACKAGE = "com.zhiliaoapp.musically"

class _IntentRequest:
    def __init__(self, original, body):
        self._original = original
        self._body = body
    def __getattr__(self, name):
        return getattr(self._original, name)
    async def json(self):
        return self._body
    async def read(self):
        return b""

_orig_handle = r._handle_http
async def _handle_http(request, state, path):
    if path != "/open_url":
        return await _orig_handle(request, state, path)
    try:
        body = await request.json()
    except Exception:
        body = {}
    url = body.get("url") if isinstance(body, dict) else None
    normalized = url.strip() if isinstance(url, str) else ""
    if (not normalized or any(c.isspace() or ord(c) < 32 for c in normalized)
            or not normalized.startswith(TIKTOK_URL_PREFIXES)):
        return web.json_response(
            {"error": "Only https://www.tiktok.com/ and https://vm.tiktok.com/ URLs are allowed"},
            status=400,
        )
    intent_body = {
        "action": "android.intent.action.VIEW",
        "dataUri": normalized,
        "packageOverride": TIKTOK_PACKAGE,
    }
    return await _orig_handle(_IntentRequest(request, intent_body), state, "/intent")
r._handle_http = _handle_http

r.start_relay(pairing_code=(H / "kod.txt").read_text().strip(), port=int(os.environ.get("ANDROID_RELAY_PORT", "8766")))
dur = threading.Event()
for s in (signal.SIGTERM, signal.SIGINT):
    signal.signal(s, lambda *_: dur.set())
dur.wait()
r.stop_relay()
