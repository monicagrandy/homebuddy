# Sourced by the build/check scripts. Keep caches inside the project.
export SWIFTPM_MODULECACHE_OVERRIDE="$APP_ROOT/.build/module-cache"
export CLANG_MODULE_CACHE_PATH="$APP_ROOT/.build/clang-cache"
# The CLT 27 SDK references a SwiftUI macro plugin only shipped with full Xcode.
# Use the installed 26.5 SDK for command-line-only Mac builds when available.
if [[ -z "${SDKROOT:-}" && "$(xcode-select -p)" == /Library/Developer/CommandLineTools && -d /Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk ]]; then
    export SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk
fi
SWIFT_ARGS=(--package-path "$APP_ROOT" --build-system native --scratch-path "$APP_ROOT/.build/native"
    --cache-path "$APP_ROOT/.build/cache" --config-path "$APP_ROOT/.build/config"
    --security-path "$APP_ROOT/.build/security" --manifest-cache local --disable-sandbox)
mkdir -p "$APP_ROOT/.build/cache" "$APP_ROOT/.build/config" "$APP_ROOT/.build/security"
