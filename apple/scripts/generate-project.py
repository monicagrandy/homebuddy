"""Generate the dependency-free iOS Xcode project from the shared Swift sources."""
import hashlib
import json
from pathlib import Path
import plistlib

root = Path(__file__).resolve().parents[1]
project = root / "HomeBuddy.xcodeproj"
project.mkdir(exist_ok=True)
objects = {}


def key(name):
    return hashlib.sha1(name.encode()).hexdigest()[:24].upper()


def obj(name, body):
    objects[key(name)] = body
    return key(name)


def ref(name):
    return key(name)


def items(values):
    return "(" + ", ".join(values) + ")"


sources = sorted((root / "Sources/HomeBuddyApp").glob("*.swift"))
for source in sources:
    file = obj(f"file:{source.name}", f'isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = "{source.name}"; sourceTree = "<group>";')
    obj(f"build:{source.name}", f"isa = PBXBuildFile; fileRef = {file};")
asset = obj("assets", 'isa = PBXFileReference; lastKnownFileType = folder.assetcatalog; path = Configuration/Assets.xcassets; sourceTree = "<group>";')
obj("assets-build", f"isa = PBXBuildFile; fileRef = {asset};")
obj("product", 'isa = PBXFileReference; explicitFileType = wrapper.application; path = HomeBuddy.app; sourceTree = BUILT_PRODUCTS_DIR;')
obj("sources-group", f'isa = PBXGroup; children = {items([ref("file:" + source.name) for source in sources])}; path = Sources/HomeBuddyApp; sourceTree = "<group>";')
obj("products-group", f'isa = PBXGroup; children = {items([ref("product")])}; name = Products; sourceTree = "<group>";')
obj("main-group", f'isa = PBXGroup; children = {items([ref("sources-group"), asset, ref("products-group")])}; sourceTree = "<group>";')
obj("local-package", 'isa = XCLocalSwiftPackageReference; relativePath = .;')
obj("core-product", f'isa = XCSwiftPackageProductDependency; package = {ref("local-package")}; productName = HomeBuddyCore;')
obj("core-link", f'isa = PBXBuildFile; productRef = {ref("core-product")};')
obj("sources-phase", f'isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; files = {items([ref("build:" + source.name) for source in sources])}; runOnlyForDeploymentPostprocessing = 0;')
obj("frameworks-phase", f'isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = {items([ref("core-link")])}; runOnlyForDeploymentPostprocessing = 0;')
obj("resources-phase", f'isa = PBXResourcesBuildPhase; buildActionMask = 2147483647; files = {items([ref("assets-build")])}; runOnlyForDeploymentPostprocessing = 0;')
for mode in ("Debug", "Release"):
    settings = {
        "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon", "CODE_SIGN_STYLE": "Automatic",
        "CURRENT_PROJECT_VERSION": "2", "GENERATE_INFOPLIST_FILE": "NO",
        "INFOPLIST_FILE": "Configuration/iOS-Info.plist", "IPHONEOS_DEPLOYMENT_TARGET": "17.0",
        "MARKETING_VERSION": "0.2.0", "PRODUCT_BUNDLE_IDENTIFIER": "chat.homebuddy.apple",
        "PRODUCT_NAME": "HomeBuddy", "SDKROOT": "iphoneos", "SUPPORTED_PLATFORMS": "iphoneos iphonesimulator",
        "SUPPORTS_MACCATALYST": "NO", "SWIFT_VERSION": "5.0", "TARGETED_DEVICE_FAMILY": "1,2",
        "SWIFT_OPTIMIZATION_LEVEL": "-Onone" if mode == "Debug" else "-O",
        "SWIFT_ACTIVE_COMPILATION_CONDITIONS": "DEBUG" if mode == "Debug" else "",
        "ENABLE_TESTABILITY": "YES" if mode == "Debug" else "NO",
        "ONLY_ACTIVE_ARCH": "YES" if mode == "Debug" else "NO",
    }
    body = " ".join(f"{name} = {json.dumps(value)};" for name, value in sorted(settings.items()))
    obj("target-" + mode, f'isa = XCBuildConfiguration; buildSettings = {{ {body} }}; name = {mode};')
    obj("project-" + mode, f'isa = XCBuildConfiguration; buildSettings = {{ CLANG_ENABLE_MODULES = YES; }}; name = {mode};')
for name in ("target", "project"):
    obj(name + "-configs", f'isa = XCConfigurationList; buildConfigurations = {items([ref(name + "-Debug"), ref(name + "-Release")])}; defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;')
obj("target", f'isa = PBXNativeTarget; buildConfigurationList = {ref("target-configs")}; buildPhases = {items([ref("sources-phase"), ref("frameworks-phase"), ref("resources-phase")])}; buildRules = (); dependencies = (); name = HomeBuddy; packageProductDependencies = {items([ref("core-product")])}; productName = HomeBuddy; productReference = {ref("product")}; productType = "com.apple.product-type.application";')
obj("project", f'isa = PBXProject; attributes = {{ BuildIndependentTargetsInParallel = YES; LastUpgradeCheck = 1600; }}; buildConfigurationList = {ref("project-configs")}; compatibilityVersion = "Xcode 14.0"; developmentRegion = en; hasScannedForEncodings = 0; knownRegions = (en, Base); mainGroup = {ref("main-group")}; packageReferences = {items([ref("local-package")])}; productRefGroup = {ref("products-group")}; projectDirPath = ""; projectRoot = ""; targets = {items([ref("target")])};')
lines = ["// !$*UTF8*$!", "{", "archiveVersion = 1;", "classes = {};", "objectVersion = 60;", "objects = {"]
lines += [f"{name} = {{ {body} }};" for name, body in sorted(objects.items())]
lines += ["};", f"rootObject = {ref('project')};", "}"]
(project / "project.pbxproj").write_text("\n".join(lines) + "\n")
schemes = project / "xcshareddata/xcschemes"
schemes.mkdir(parents=True, exist_ok=True)
reference = f'<BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{ref("target")}" BuildableName="HomeBuddy.app" BlueprintName="HomeBuddy" ReferencedContainer="container:HomeBuddy.xcodeproj"/>'
(schemes / "HomeBuddy.xcscheme").write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="1600" version="1.3">
<BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES"><BuildActionEntries><BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">{reference}</BuildActionEntry></BuildActionEntries></BuildAction>
<LaunchAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.IDEFoundation.Launcher.LLDB" launchStyle="0" useCustomWorkingDirectory="NO" ignoresPersistentStateOnLaunch="NO" debugDocumentVersioning="YES" debugServiceExtension="internal" allowLocationSimulation="YES"><BuildableProductRunnable runnableDebuggingMode="0">{reference}</BuildableProductRunnable></LaunchAction>
<ProfileAction buildConfiguration="Release" shouldUseLaunchSchemeArgsEnv="YES" savedToolIdentifier="" useCustomWorkingDirectory="NO" debugDocumentVersioning="YES"><BuildableProductRunnable runnableDebuggingMode="0">{reference}</BuildableProductRunnable></ProfileAction>
<AnalyzeAction buildConfiguration="Debug"/><ArchiveAction buildConfiguration="Release" revealArchiveInOrganizer="YES"/>
</Scheme>
''')
info = plistlib.loads((root / "Configuration/Info.plist").read_bytes())
for name in ("NSPrincipalClass", "LSMinimumSystemVersion", "LSApplicationCategoryType", "CFBundleIconFile"):
    info.pop(name, None)
info["UILaunchScreen"] = {}
info["UISupportedInterfaceOrientations"] = ["UIInterfaceOrientationPortrait", "UIInterfaceOrientationLandscapeLeft", "UIInterfaceOrientationLandscapeRight"]
info["UISupportedInterfaceOrientations~ipad"] = info["UISupportedInterfaceOrientations"] + ["UIInterfaceOrientationPortraitUpsideDown"]
(root / "Configuration/iOS-Info.plist").write_bytes(plistlib.dumps(info))
print(f"Generated {project}")
