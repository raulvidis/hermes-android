"""macOS per-user relay. Run with Python 3.11+ and aiohttp in a stable venv.

Set ANDROID_BRIDGE_TOKEN in ~/.hermes/.env (chmod 600). Existing relay host,
port and TLS settings apply. Stop any other listener on that port first.
Run python contrib/relay_launchd.py install to start now and at login.
Keep the venv outside the checkout and Desktop, Documents or Downloads
(for example ~/.venvs/hermes-relay). Repeat install after code changes or
credential rotation. Use absolute paths for TLS files.
Use status for process state and uninstall to remove the agent and its code.
No sudo. The default bind remains localhost. Use TLS for remote connections.
"""

import argparse
import errno
import logging
import os
import plistlib
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

LABEL = "com.hermesandroid.relay"
HOME = Path.home()
DOMAIN = f"gui/{os.getuid()}"
AGENT = HOME / "Library/LaunchAgents" / f"{LABEL}.plist"
APP = HOME / "Library/Application Support" / LABEL
SCRIPT = Path(__file__).resolve()
STARTUP = APP / "startup.log"


def configuration():
    return {
        "Label": LABEL,
        "WorkingDirectory": str(APP),
        "ProgramArguments": [
            "/usr/bin/env",
            "-i",
            f"HOME={HOME}",
            f"HERMES_HOME={HOME / '.hermes'}",
            "PATH=/usr/bin:/bin:/usr/sbin:/sbin",
            sys.executable,
            "-I",
            "-B",
            str(APP / SCRIPT.name),
            "run",
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 30,
        "StandardOutPath": os.devnull,
        "StandardErrorPath": os.devnull,
    }


def launchctl(*args):
    return subprocess.run(
        ["/bin/launchctl", *args], capture_output=True, text=True, check=False
    )


def status():
    result = launchctl("print", f"{DOMAIN}/{LABEL}")
    if result.returncode:
        return "unloaded"
    running = any(
        line.strip() == "state = running" for line in result.stdout.splitlines()
    )
    return "running" if running else "waiting"


def unload(timeout=12):
    if status() == "unloaded":
        return
    # bootout can return EINPROGRESS while launchd waits for the old process.
    # The job disappearing is authoritative, even if bootout raced another stop.
    result = launchctl("bootout", f"{DOMAIN}/{LABEL}")
    deadline = time.monotonic() + timeout
    while status() != "unloaded":
        if time.monotonic() >= deadline:
            raise SystemExit(
                f"Timed out unloading relay (bootout exit {result.returncode})"
            )
        time.sleep(0.2)


def write_startup(message):
    # Publish a complete record with mode 0600. Never copy exception text,
    # bind addresses, credentials or certificate paths into this file.
    with NamedTemporaryFile(mode="w", dir=APP, delete=False) as out:
        out.write(message + "\n")
    os.replace(out.name, STARTUP)


def startup_error(exc):
    cause = exc.__cause__ or exc
    if isinstance(cause, ssl.SSLError):
        return "TLS certificate or key error"
    if isinstance(cause, OSError) and cause.errno == errno.EADDRINUSE:
        return "Address already in use"
    if isinstance(cause, OSError) and cause.errno in (errno.ENOENT, errno.EACCES):
        return "Missing or inaccessible file. Check TLS configuration"
    return type(cause).__name__


def wait_for_listener(timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if STARTUP.exists():
            record = STARTUP.read_text().strip()
            if record.startswith("error "):
                raise SystemExit(f"Relay startup failed. See {STARTUP}")
            if record.startswith("ready "):
                result = launchctl("print", f"{DOMAIN}/{LABEL}")
                if any(
                    line.strip() == f"pid = {record[6:]}"
                    for line in result.stdout.splitlines()
                ):
                    return
        time.sleep(0.2)
    raise SystemExit(
        f"Relay did not confirm startup. Check the Python environment and {STARTUP}"
    )


def check_interpreter():
    # Resolve the directory only. A venv's python often links to a system binary,
    # but pyvenv.cfg and packages are still accessed through the venv path.
    directory = Path(sys.executable).parent.resolve()
    restricted = [HOME / name for name in ("Desktop", "Documents", "Downloads")]
    if any(directory.is_relative_to(root) for root in [SCRIPT.parents[1], *restricted]):
        raise SystemExit(
            "Use a stable Python environment such as ~/.venvs/hermes-relay"
        )


def install():
    check_interpreter()
    import aiohttp  # noqa: F401 -- check the interpreter before replacing a working agent

    env = HOME / ".hermes/.env"
    if not env.is_file() or env.stat().st_mode & 0o077:
        raise SystemExit("Create a private ~/.hermes/.env (chmod 600) first")
    sys.path.insert(0, str(SCRIPT.parents[1] / "tools"))
    import android_relay

    os.environ["HERMES_HOME"] = str(env.parent)
    if not android_relay._env_file_vars().get("ANDROID_BRIDGE_TOKEN"):
        raise SystemExit("Missing relay credential in ~/.hermes/.env")
    APP.mkdir(mode=0o700, parents=True, exist_ok=True)
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    unload()
    STARTUP.unlink(missing_ok=True)
    # A checkout may be a temporary worktree, or on an unmounted volume at login.
    for source in (SCRIPT, SCRIPT.parents[1] / "tools/android_relay.py"):
        shutil.copyfile(source, APP / source.name)
    with NamedTemporaryFile(dir=AGENT.parent, delete=False) as out:
        plistlib.dump(configuration(), out)
    os.replace(out.name, AGENT)
    if launchctl("bootstrap", DOMAIN, str(AGENT)).returncode:
        raise SystemExit(
            "Could not bootstrap relay. Check launchctl and the GUI session."
        )
    wait_for_listener()


def run():
    logging.disable(logging.CRITICAL)
    sys.path.insert(0, str(SCRIPT.parent))
    stopped = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.set())
    try:
        import android_relay as relay

        config = relay._env_file_vars()
        credential = config.get("ANDROID_BRIDGE_TOKEN")
        if not credential:
            write_startup("error Missing relay credential")
            raise SystemExit(1)
        if bool(config.get("ANDROID_RELAY_CERT")) != bool(
            config.get("ANDROID_RELAY_KEY")
        ):
            write_startup("error Incomplete TLS configuration")
            raise SystemExit(1)
        # start_relay waits for TCPSite.start and raises on bind or TLS errors.
        relay.start_relay(pairing_code=credential)
        write_startup(f"ready {os.getpid()}")
    except Exception as exc:  # noqa: BLE001 -- isolate arbitrary dependency errors without logging their contents
        write_startup(f"error {startup_error(exc)}")
        raise SystemExit(1) from None
    while not stopped.wait(15):
        if not relay.is_relay_running():
            raise SystemExit(1)
    relay.stop_relay()


def main():
    if sys.argv[1:] == ["run"]:
        run()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "status", "uninstall"))
    action = parser.parse_args().action
    if sys.platform != "darwin" or not os.getuid():
        raise SystemExit("Run as the signed-in macOS user")
    if action == "install":
        install()
    elif action == "uninstall":
        unload()
        AGENT.unlink(missing_ok=True)
        for name in (SCRIPT.name, "android_relay.py", STARTUP.name):
            (APP / name).unlink(missing_ok=True)
        if APP.exists() and not any(APP.iterdir()):
            APP.rmdir()
    print(status())


if __name__ == "__main__":
    main()
