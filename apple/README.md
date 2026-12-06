# HomeBuddy for Mac and iPhone

A native SwiftUI household app for the milestone 1 API. It includes individual
Cognito sign-in, household creation/joining, invitations and member management,
shared lists, todos with notes/assignment/due dates, and a PDF document library.
It makes no LLM calls and does not queue writes offline.

## Run on this Mac

The Mac build needs Apple's command-line developer tools and Python 3. Full Xcode
and a paid Apple developer account are not required for this local build.

From the repository root:

```sh
apple/scripts/build-mac.sh
open apple/build/release/HomeBuddy.app
```

The resulting `apple/build/release/HomeBuddy.app` is a normal app bundle. You can
run it in place or copy it to your Applications folder. It is signed locally with
an ad hoc signature for development; it is not a notarized app for distributing
to other people's Macs. Rebuilding may require granting it access to its own
Keychain item again. No credentials are included in the bundle.

The build scripts keep caches in `apple/.build`, use SwiftPM's native build engine,
and prefer the installed macOS 26.5 SDK on command-line-only installations. The
27 command-line SDK references a SwiftUI macro plugin that currently requires
full Xcode. With a different toolchain, set `SDKROOT` explicitly if necessary.
The deployment target is macOS 14 or newer.

## Sign in

The app connects directly to `https://api.homebuddy.chat`. Choose **Sign in** to
open the existing Cognito login in the system browser. There are no server URL,
local connection, or development-password options in the app.

The bundled public configuration lives in
`Sources/HomeBuddyCore/Configuration.swift`. Mac and iPhone use the existing
first-party public mobile client (`q04326o6uiab7tlkoqtq68knb`), authorization code
with PKCE, `openid email`, and the already-registered callback
`homebuddy://auth/callback`. The app contains no client secret or test password.
The OS URL handler in `Configuration/Info.plist` must match that callback scheme.

Deploy the `/v1` server routes before using the app; see the
[Lightsail deployment steps](../docs/household-core.md#deploy-to-lightsail).
The existing `backend.api:app` serves both lists and the document library. Ensure
`COGNITO_MOBILE_APP_CLIENT_IDS` includes the bundled mobile client, preserving any
other configured IDs. Every person, including an email +tag alias used for tests,
needs a Cognito account and any beta group required by `COGNITO_ALLOWED_GROUPS`.
No automatic account or shared-password bypass is deployed.

After sign-in, create a household or choose **Join with invitation** and paste the
owner's token while signed in with the invited, verified email address. Passwords
never enter the app. Only the refresh token is saved in Keychain, isolated by
server/domain/client; short-lived ID and access tokens and household contents
remain in memory. The app ignores connection settings saved by older local builds
and never reuses a local server's tokens for the hosted API.

Signing out clears local credentials immediately and attempts server-side refresh
revocation in the background. If Keychain cleanup fails, sign-in is blocked until
cleanup can be retried. A temporary network failure during restore retains the
refresh token and offers retry instead of silently signing out.

## Collaboration

The app refreshes when opened, resumed, or switched to another household/section,
and every 15 seconds while active. Refresh is also available manually. No
background polling runs while the scene is inactive. A disconnected server leaves
a connection warning; writes report network failures and are never queued.

All edit/delete requests carry the last-read version. A 409 preserves an editor's
draft and shows current server values, letting the user explicitly keep their edits
with the new version or load the other person's changes. There is no automatic
retry after a conflict or an ambiguous network failure. After an uncertain create,
refresh before creating again. API 401s are retried once after serialized refresh;
requests from an old session cannot be replayed as a newly signed-in user.

An owner can invite, revoke invitations, promote/demote members, and remove them.
Members can leave themselves. The backend enforces the final-owner rule. Account
deletion uses the existing shared-data retention/ownership rules and provides a
retry if Cognito deletion fails after local deletion. A pending deletion records
only the original account subject locally and survives app restarts. Retrying uses
that original account without bootstrap, so a deleted profile is not recreated.
Signing in as another person cannot carry out the original account’s pending deletion.

## Documents

Choose a PDF up to 50 MB, a name, and its type. Uploads use an idempotency key so
retrying the same upload does not add it twice. The app displays indexing status,
errors, ready documents, and deletion controls. Opening an uploaded PDF uses
`GET /documents/{entry_id}/file?household_id=…` with bearer authentication. The file
is displayed in PDFKit from memory; the client does not write an offline document
cache. Source URLs are opened in the system browser without an API bearer token.

The original PDF is available to household members. Indexing still redacts text
before chunking/embedding and blocks failed redaction; the original is not a
redacted file. The new original-file route is intended for the household UI,
not agent retrieval tools. Private MCP/Muse connections are now available under
**Household → Agent connections**. See [private agent setup](../docs/agent-connections.md)
for scopes, token handling, deployment, and the Muse acceptance test. Connections
use supplied, expiring bearer tokens; OAuth-only connector flows are not supported.
The core-only server shows a document-library connection notice instead of
presenting an empty library as if documents had been deleted.

## iPhone project

Open `apple/HomeBuddy.xcodeproj` in full Xcode, select the **HomeBuddy** scheme,
and select an iPhone simulator or your connected iPhone. Set your development team
and, if needed, a unique bundle identifier in Signing & Capabilities. The project
uses the same SwiftUI screens and the local `HomeBuddyCore` Swift package. It has
no third-party package dependencies. The deployment target is iOS 17 or newer.

The project is committed and can be regenerated after adding app source files:

```sh
python3 apple/scripts/generate-project.py
```

With full Xcode selected, the simulator build can also be run from the repository
root (replace the device ID with one from `xcrun simctl list devices available`):

```sh
xcodebuild -project apple/HomeBuddy.xcodeproj -scheme HomeBuddy \
  -configuration Debug -destination 'platform=iOS Simulator,id=DEVICE_ID' \
  -derivedDataPath apple/build/ios CODE_SIGN_IDENTITY=- build
xcrun simctl boot DEVICE_ID # omit if it is already booted
xcrun simctl install DEVICE_ID apple/build/ios/Build/Products/Debug-iphonesimulator/HomeBuddy.app
xcrun simctl launch DEVICE_ID chat.homebuddy.apple
```

Keep signing enabled for simulator runs: local ad hoc signing supplies the
simulated application identifier needed by Keychain. Disabling signing can build
the app but prevents sign-in credentials from being saved.

Validated on December 6, 2026 with Xcode 27.2: the Debug simulator build and
unsigned Release build for a physical iPhone both compile. The app launches on
an iPhone 18 Pro simulator running iOS 27.2; welcome, connection settings, list
cards, and todo rows were visually checked. All 15 native core checks pass with
the Xcode toolchain. The hosted Cognito authorize endpoint accepts the bundled
client and callback. Completing live sign-in, document uploads, and installation
on a physical iPhone still require server deployment, a Cognito account, and
device signing.

## Checks and visual preview

```sh
apple/scripts/check.sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests
```

`HomeBuddyChecks` is an executable async test runner that works with command-line
Apple tools without XCTest. It checks PKCE/callback validation, token rotation,
concurrent refresh, sign-out races, 401 replay boundaries, conflicts, multipart
uploads, and Swift decoding of real backend responses. Its transport and token
vault are in-memory fakes; it never signs into a real account or touches Keychain.
The fixture is verified against the FastAPI app by `tests/core/test_apple_contract.py`.
To intentionally refresh it:

```sh
UPDATE_APPLE_FIXTURES=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/core/test_apple_contract.py
```

For a read-only visual check with sample data, build the separate preview bundle:

```sh
apple/scripts/build-mac.sh preview
open apple/build/preview/HomeBuddy.app
```

The preview bundle has a separate application identifier, and its sidebar labels
it as sample data. This preview does not establish a session,
perform network calls, or allow writes. The fixture entry point is compiled out
of the release app.
