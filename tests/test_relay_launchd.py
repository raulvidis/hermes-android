import os
import plistlib
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from contrib import relay_launchd as agent


def test_configuration_has_no_credentials(monkeypatch):
    private = secrets.token_hex(24)
    monkeypatch.setenv("ANDROID_BRIDGE_TOKEN", private)
    config = agent.configuration()
    assert private.encode() not in plistlib.dumps(config)
    assert config["WorkingDirectory"] == str(agent.APP)
    assert config["ProgramArguments"][:2] == ["/usr/bin/env", "-i"]
    assert config["RunAtLoad"] and config["KeepAlive"]
    assert config["ThrottleInterval"] >= 30
    assert config["StandardOutPath"] == config["StandardErrorPath"] == os.devnull


@pytest.mark.parametrize("folder", ["Desktop", "Documents", "Downloads", "checkout"])
def test_unstable_venv_is_rejected_before_unloading(tmp_path, monkeypatch, folder):
    monkeypatch.setattr(agent, "HOME", tmp_path)
    monkeypatch.setattr(agent, "SCRIPT", tmp_path / "checkout/contrib/relay_launchd.py")
    python = tmp_path / folder / "venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    monkeypatch.setattr(sys, "executable", str(python))
    with pytest.raises(SystemExit, match="stable Python"):
        agent.check_interpreter()


@pytest.mark.skipif(
    sys.platform != "darwin" or not os.getenv("TEST_RELAY_LAUNCHD"),
    reason="opt-in, requires macOS GUI login",
)
def test_launchd_restart(tmp_path):
    # Give the disposable job its own label, home, port and credentials.
    label = f"com.hermesandroid.test.{secrets.token_hex(5)}"
    script = tmp_path / "contrib/relay_launchd.py"
    script.parent.mkdir()
    script.write_text(agent.SCRIPT.read_text().replace(agent.LABEL, label))
    (tmp_path / "tools").symlink_to(Path.cwd() / "tools")
    env = tmp_path / ".hermes/.env"
    env.parent.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env.write_text(
        f"ANDROID_BRIDGE_TOKEN={secrets.token_hex(24)}\n"
        f"ANDROID_RELAY_PORT={port}\nANDROID_RELAY_HOST=127.0.0.1\n"
    )
    env.chmod(0o600)

    def execute(action):
        return subprocess.check_output(
            [sys.executable, str(script), action],
            env={**os.environ, "HOME": str(tmp_path)},
            text=True,
        ).strip()

    def wait_listener(wanted):
        for _ in range(200):
            with socket.socket() as client:
                if (client.connect_ex(("127.0.0.1", port)) == 0) == wanted:
                    return
            time.sleep(0.25)
        pytest.fail("Unexpected listener state")

    try:
        execute("install")
        wait_listener(True)
        assert execute("status") == "running"
        assert (
            agent.launchctl("kill", "SIGKILL", f"{agent.DOMAIN}/{label}").returncode
            == 0
        )
        wait_listener(False)
        wait_listener(True)
    finally:
        execute("uninstall")
    wait_listener(False)
    assert execute("status") == "unloaded"
    assert not (tmp_path / "Library/LaunchAgents" / f"{label}.plist").exists()
