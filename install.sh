#!/usr/bin/env bash
# One-liner install for hermes-android plugin into hermes-agent v0.3.0+
#
# Usage:
#   curl -sSL https://raw.githubusercontent.com/raulvidis/hermes-android/main/install.sh | bash
#
set -euo pipefail

PLUGIN_DIR="$HOME/.hermes/plugins/hermes-android"
REPO="https://github.com/raulvidis/hermes-android.git"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "Installing hermes-android plugin..."

# Clone just the plugin directory (shallow, single-branch)
git clone --depth 1 --single-branch "$REPO" "$TMP_DIR" 2>/dev/null

# Copy plugin into place
mkdir -p "$HOME/.hermes/plugins"
rm -rf "$PLUGIN_DIR"
cp -r "$TMP_DIR/hermes-android-plugin" "$PLUGIN_DIR"

# Install Python dependencies (aiohttp, requests) if missing
for dep in aiohttp requests; do
    if ! python3 -c "import $dep" 2>/dev/null; then
        echo "Installing $dep..."
        pip install "$dep" 2>/dev/null || pip3 install "$dep" 2>/dev/null || echo "Warning: could not install $dep — install it manually"
    fi
done

echo "✓ hermes-android plugin installed to $PLUGIN_DIR"
echo "  Restart hermes-gateway, then run /plugins to verify."
