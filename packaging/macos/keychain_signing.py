"""Use a specific signing keychain for PyInstaller's native signing operations."""
import subprocess


def configure(osxutils, keychain):
    # PyInstaller 6.22.3 exposes an identity but not a keychain in its spec API.
    # Keep its original ad-hoc signing path; supply explicit keychain for real identities.
    original = osxutils.sign_binary

    def sign_binary(filename, identity=None, entitlements_file=None, deep=False):
        if not identity or identity == "-":
            return original(filename, identity, entitlements_file, deep)
        command = ["/usr/bin/codesign", "--force", "--all-architectures",
                   "--sign", identity, "--keychain", keychain, "--timestamp", "--options=runtime"]
        if entitlements_file:
            command.extend(["--entitlements", entitlements_file])
        if deep:
            command.append("--deep")
        command.append(str(filename))
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"codesign failed for {filename}: {result.stderr or result.stdout}")

    osxutils.sign_binary = sign_binary
