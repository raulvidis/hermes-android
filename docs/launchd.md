# macOS relay LaunchAgent

Use this optional standalone relay when a gateway is not already running a relay on the same port. It starts at GUI login and launchd restarts it after a crash. Run the commands from the checkout as the signed-in user, without sudo.

## Installation

Use Python 3.11 or newer. Keep the virtual environment outside the checkout and the macOS Desktop, Documents and Downloads folders.

```sh
python3 -m venv ~/.venvs/hermes-relay
~/.venvs/hermes-relay/bin/python -m pip install 'aiohttp>=3.9'
chmod 600 ~/.hermes/.env
~/.venvs/hermes-relay/bin/python contrib/relay_launchd.py install
```

Set `ANDROID_BRIDGE_TOKEN` in your private `~/.hermes/.env` before installation. Keep it out of command lines and plists. The default listener is localhost on port 8766. See [connection settings](configuration.md) for host and port overrides. For remote access, use TLS. Set both `ANDROID_RELAY_CERT` and `ANDROID_RELAY_KEY` to absolute paths or use a trusted TLS proxy.

The installer copies the runtime to `~/Library/Application Support/com.hermesandroid.relay`. Keep the virtual environment in place. Repeat install after a code update or credential rotation. It waits for the previous job to unload, then checks that the new process has opened its listener.

## Verification

```sh
~/.venvs/hermes-relay/bin/python contrib/relay_launchd.py status
```

Status reports process state. Check the latest startup result in `~/Library/Application Support/com.hermesandroid.relay/startup.log` (mode 0600). A ready record identifies the process that opened the listener. A startup error replaces it with a short diagnostic. If the address is busy, stop the competing relay or choose a free port. For TLS errors, check the file paths and permissions. Reinstall after correcting the configuration.

For an isolated macOS test with development dependencies installed, run `TEST_RELAY_LAUNCHD=1 python -m pytest -q tests/test_relay_launchd.py`. It uses a temporary home, unique job label and loopback port to test startup errors, reinstall, crash recovery and removal.

## Removal

```sh
~/.venvs/hermes-relay/bin/python contrib/relay_launchd.py uninstall
```

This unloads the job and removes its plist, runtime copies and startup record. The private configuration and virtual environment remain in place.
