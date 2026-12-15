import os
from pathlib import Path

spec_dir = Path(SPECPATH)
package_dir = spec_dir.parents[1] / "src/engine_dj_auto_sync"
stage = Path(os.environ["AUTOSYNC_MAC_STAGE"])
version = os.environ["AUTOSYNC_MAC_VERSION"]
identity = os.environ.get("AUTOSYNC_MAC_APP_IDENTITY")
name = "Seventh Sun Engine DJ AutoSync"

signing_keychain = os.environ.get("AUTOSYNC_MAC_SIGNING_KEYCHAIN")
if identity and signing_keychain:
    import runpy
    from PyInstaller.utils import osx as osxutils
    runpy.run_path(str(spec_dir / "keychain_signing.py"))["configure"](osxutils, signing_keychain)

analysis = Analysis(
    [str(spec_dir / "launch.py")],
    pathex=[str(spec_dir.parents[1] / "src")],
    binaries=[(str(stage / "autosync-vision"), ".")],
    datas=[
        (str(stage / "notices"), "licenses"),
        (str(package_dir / "User-Guide.txt"), "engine_dj_auto_sync"),
        (str(package_dir / "assets/seventh-sun.png"), "engine_dj_auto_sync/assets"),
    ],
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz, analysis.scripts, [],
    exclude_binaries=True, name="AutoSync", console=False,
    target_arch=os.environ["AUTOSYNC_MAC_ARCH"],
    codesign_identity=identity,
    entitlements_file=str(spec_dir / "Entitlements.plist") if identity else None,
)
collection = COLLECT(exe, analysis.binaries, analysis.datas, name=name)
app = BUNDLE(
    collection, name=name + ".app",
    icon=str(spec_dir / "AutoSync.icns"),
    bundle_identifier="com.seventhsunstudio.enginedj.autosync.app",
    version=version,
    info_plist={
        "CFBundleDisplayName": name,
        "CFBundleVersion": version,
        "LSMinimumSystemVersion": "14.0",
        "NSAppleEventsUsageDescription": "AutoSync uses System Events to read the Engine DJ window and send keyboard shortcuts.",
        "NSRemovableVolumesUsageDescription": "AutoSync reads the music and Engine DJ database folders you select on removable drives.",
        "NSNetworkVolumesUsageDescription": "AutoSync reads the music folders you select on network volumes.",
    },
)
