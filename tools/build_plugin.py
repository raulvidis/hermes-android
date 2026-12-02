#!/usr/bin/env python3
"""Single-source build for the installable plugin (findings #3, #51).

Canonical sources: tools/android_tool.py, tools/android_relay.py,
skills/android/SKILL.md. Generated outputs: hermes-android-plugin/
android_tool.py, android_relay.py, skill.md (+ plugin.yaml version stamp
from pyproject.toml, finding #32).

The plugin directory is what install.sh copies into ~/.hermes/plugins, so
it must stay self-contained (relative imports only) — a live import shim
cannot work there. Generation keeps one implementation while keeping the
installed copy standalone.

The only intentional divergences from the canonical copy are the relative
android_relay import in android_setup, the plugin registration tail
(registration lives in this package's __init__.py), the install hint
wording, and this header.

Usage: python3 tools/build_plugin.py [--check]
  --check: exit 1 (printing the stale files) instead of writing.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_TOOL = ROOT / "tools" / "android_tool.py"
TOOLS_RELAY = ROOT / "tools" / "android_relay.py"
SKILL_SRC = ROOT / "skills" / "android" / "SKILL.md"
PLUGIN_DIR = ROOT / "hermes-android-plugin"

TOOL_HEADER_OLD = '''"""
hermes-android tool — registers android_* tools into hermes-agent registry.

NOTE: This file must be kept in sync with hermes-android-plugin/android_tool.py.
      The only difference is the import path for android_relay (see android_setup).
      Apply any bug fixes or feature changes to BOTH files.
'''

TOOL_HEADER_NEW = '''"""
hermes-android tool — registers android_* tools into hermes-agent registry.

NOTE: Canonical copy. hermes-android-plugin/android_tool.py is GENERATED
      from this file by tools/build_plugin.py — never edit the plugin copy
      by hand (single-source build, findings #3/#51).
'''

PLUGIN_HEADER = '''"""hermes-android tool — 42 android_* tool handlers + schemas.

NOTE: GENERATED FILE — do not edit by hand. Built from tools/android_tool.py
      by tools/build_plugin.py (single-source build, findings #3/#51).
      The only differences from the canonical copy are the relative
      android_relay import in android_setup, the plugin registration tail
      (registration lives in this package's __init__.py), and this header.

Used by the plugin's __init__.py to register tools into hermes-agent
via ctx.register_tool().
"""\n'''

RELAY_IMPORT_OLD = """            from tools.android_relay import (
                is_phone_connected,
                set_pairing_code,
                start_relay,
            )
"""

RELAY_IMPORT_NEW = """            from .android_relay import (
                is_phone_connected,
                set_pairing_code,
                start_relay,
            )
"""

INSTALL_MSG_OLD = "Make sure hermes-android is installed."
INSTALL_MSG_NEW = "Make sure hermes-android plugin is installed."

REGISTRY_TAIL_RE = re.compile(
    r"\n# ── Registry registration ─"
    r"─────────────────────────────────────────────────────\n.*",
    re.DOTALL,
)


def build_tool() -> str:
    text = TOOLS_TOOL.read_text(encoding="utf-8")
    if TOOL_HEADER_OLD not in text:
        raise SystemExit("tools/android_tool.py header changed — update TOOL_HEADER_OLD")
    text = text.replace(TOOL_HEADER_OLD, TOOL_HEADER_NEW, 1)
    # The generated copy lives in the plugin package: same handlers, but its
    # own header (it registers via __init__.py, not the registry tail).
    header_end = text.index('\n"""\n') + len('\n"""\n')
    text = PLUGIN_HEADER + text[header_end:]
    if RELAY_IMPORT_OLD not in text:
        raise SystemExit("android_setup relay import changed — update RELAY_IMPORT_OLD")
    text = text.replace(RELAY_IMPORT_OLD, RELAY_IMPORT_NEW, 1)
    if INSTALL_MSG_OLD not in text:
        raise SystemExit("install hint changed — update INSTALL_MSG_OLD")
    text = text.replace(INSTALL_MSG_OLD, INSTALL_MSG_NEW, 1)
    text, n = REGISTRY_TAIL_RE.subn("", text)
    if n != 1:
        raise SystemExit("registry tail not found — update REGISTRY_TAIL_RE")
    return text.rstrip("\n") + "\n"


def build_relay() -> str:
    return TOOLS_RELAY.read_text(encoding="utf-8")


def build_skill() -> str:
    return SKILL_SRC.read_text(encoding="utf-8")


def plugin_version() -> str:
    for line in (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines():
        if line.startswith("version"):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("no version in pyproject.toml")


def stamp_plugin_yaml() -> str:
    path = PLUGIN_DIR / "plugin.yaml"
    text = path.read_text(encoding="utf-8")
    version = plugin_version()
    new, n = re.subn(r"(?m)^version: .*$", f"version: {version}", text, count=1)
    if n != 1:
        raise SystemExit("no version: line in plugin.yaml")
    return new


def main() -> int:
    check = "--check" in sys.argv[1:]
    outputs = {
        PLUGIN_DIR / "android_tool.py": build_tool(),
        PLUGIN_DIR / "android_relay.py": build_relay(),
        PLUGIN_DIR / "skill.md": build_skill(),
        PLUGIN_DIR / "plugin.yaml": stamp_plugin_yaml(),
    }
    stale = [
        str(path) for path, text in outputs.items() if path.read_text(encoding="utf-8") != text
    ]
    if check:
        if stale:
            print("stale generated files:")
            for path in stale:
                print(f"  {path}")
            return 1
        print("plugin copies are in sync")
        return 0
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8")
    print("wrote " + ", ".join(str(p) for p in outputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
