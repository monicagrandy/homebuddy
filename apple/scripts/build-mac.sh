#!/bin/bash
set -euo pipefail
APP_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_VARIANT="${1:-release}"
if [[ "$BUILD_VARIANT" != release && "$BUILD_VARIANT" != debug && "$BUILD_VARIANT" != preview ]]; then
    echo "Usage: build-mac.sh [release|debug|preview]" >&2
    exit 2
fi
BUILD_CONFIGURATION="$BUILD_VARIANT"
if [[ "$BUILD_VARIANT" == preview ]]; then BUILD_CONFIGURATION=debug; fi
source "$APP_ROOT/scripts/swift-env.sh"
swift build "${SWIFT_ARGS[@]}" -c "$BUILD_CONFIGURATION" --product HomeBuddy
BINARY_DIR="$(swift build "${SWIFT_ARGS[@]}" -c "$BUILD_CONFIGURATION" --show-bin-path)"
APP_BUNDLE="$APP_ROOT/build/$BUILD_VARIANT/HomeBuddy.app"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
cp "$BINARY_DIR/HomeBuddy" "$APP_BUNDLE/Contents/MacOS/HomeBuddy"
python3 - "$APP_ROOT/Configuration/Info.plist" "$APP_BUNDLE/Contents/Info.plist" "$BUILD_VARIANT" <<'PY'
import plistlib
import sys
from pathlib import Path
info = plistlib.loads(Path(sys.argv[1]).read_bytes())
info['CFBundleIdentifier'] = 'chat.homebuddy.apple'
if sys.argv[3] == 'preview':
    info['CFBundleIdentifier'] += '.preview'
    info['CFBundleName'] = info['CFBundleDisplayName'] = 'HomeBuddy Preview'
info['CFBundleExecutable'] = 'HomeBuddy'
Path(sys.argv[2]).write_bytes(plistlib.dumps(info))
PY
if [[ "$BUILD_VARIANT" == preview ]]; then
    cp "$APP_ROOT/Tests/Fixtures/core.json" "$APP_BUNDLE/Contents/Resources/VisualCheck.json"
fi
swift -module-cache-path "$APP_ROOT/.build/module-cache" "$APP_ROOT/scripts/icon.swift" "$APP_ROOT/.build/HomeBuddy.iconset"
python3 "$APP_ROOT/scripts/package-icon.py" "$APP_ROOT/.build/HomeBuddy.iconset" "$APP_BUNDLE/Contents/Resources/HomeBuddy.icns"
codesign --force --sign - "$APP_BUNDLE"
codesign --verify --strict "$APP_BUNDLE"
echo "Built $APP_BUNDLE"
