#!/bin/bash
set -euo pipefail
APP_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$APP_ROOT/scripts/swift-env.sh"
swift run "${SWIFT_ARGS[@]}" HomeBuddyChecks
