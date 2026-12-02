#!/usr/bin/env python3
"""Standalone relay daemon for hermes-android. Runs the WebSocket relay persistently."""

import logging
import os
import signal
import sys
import threading

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s"
)
logger = logging.getLogger("hermes-relay-daemon")


def _import_relay():
    """Import the installed package; fall back to a repo checkout layout.

    Finding #57: no sys.path surgery as the primary path — a pip-installed
    hermes-android (or hermes-agent, which carries the production copy)
    provides `tools.android_relay` directly.
    """
    try:
        from tools.android_relay import start_relay, stop_relay

        return start_relay, stop_relay, "installed package"
    except ImportError:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in (os.path.dirname(here), os.path.expanduser("~/.hermes/plugins")):
        if os.path.isdir(os.path.join(candidate, "tools")):
            sys.path.insert(0, candidate)
            try:
                from tools.android_relay import start_relay, stop_relay

                return start_relay, stop_relay, candidate
            except ImportError:
                sys.path.remove(candidate)
    raise ImportError(
        "tools.android_relay not found: pip install hermes-android, or run "
        "this daemon from a hermes-android checkout"
    )


def main():
    pairing_code = os.getenv("ANDROID_BRIDGE_TOKEN")
    port = int(os.getenv("ANDROID_RELAY_PORT", "8766"))

    if not pairing_code:
        logger.error(
            "ANDROID_BRIDGE_TOKEN not set. Set it in ~/.hermes/.env or environment."
        )
        sys.exit(1)

    start_relay, stop_relay, source = _import_relay()
    logger.info("Using relay implementation from %s", source)

    start_relay(pairing_code=pairing_code, port=port)
    logger.info("Relay started on port %d with pairing code ****", port)

    stop_event = threading.Event()

    def handle_signal(signum, frame):
        logger.info("Received signal %s, shutting down...", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    stop_event.wait()
    stop_relay()
    logger.info("Daemon exiting")


if __name__ == "__main__":
    main()
