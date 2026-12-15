# AutoSync Jenkins pipeline

Create a Pipeline job named `SeventhSunEngineDJAutoSync` in the Jenkins folder
`Seventh Sun Studio`. Use Pipeline script from SCM, Git, repository
`https://github.com/Soily/SeventhSunEngineDJAutoSync.git`, checkout credential
`github-jenkins-checkout-https`, branch `*/main`, script path `Jenkinsfile`.

The pipeline expects these existing node labels:

- `bserver-linux`: Git and Python 3.11+ for the coordinator and draft creation.
- `windows-x64`: native Python 3.13 (`py -3.13`), installer prerequisites as in
  the existing Windows build task.
- `macos-arm64`: native Homebrew Python 3.13, Xcode command line tools, the
  existing Developer ID Application and Installer identities and notarization
  profile accessible to the Jenkins agent account. The existing macOS release
  task reads `AUTOSYNC_MAC_APP_IDENTITY`, `AUTOSYNC_MAC_INSTALLER_IDENTITY`,
  `AUTOSYNC_MAC_NOTARY_PROFILE` / `SSS_NOTARY_PROFILE`, and
  `AUTOSYNC_MAC_NOTARY_KEYCHAIN` / `SSS_SIGNING_KEYCHAIN` when configured.
  Unlock/configure the signing keychain through the existing agent setup; do
  not add secrets to the repository. The native builder cannot prompt for a
  keychain password in a non-interactive Jenkins session.

The existing Jenkins secret-text credential `github-release-token` must have
GitHub contents write access for this repository. No token is required for a
Development build. Jenkins Pipeline, Git, Credentials Binding, and JUnit
plugins are used.

`MODE=Development` builds the normal Windows installer and a macOS `-test.pkg`
without GitHub actions. `MODE=Release` uses the existing signed/notarized macOS
builder, archives the same-commit installers and SHA256 sidecars and creates a
GitHub draft. The Windows build uses the existing NSIS setup task; this does
not add Windows code signing. Publication remains manual on GitHub.

Both platform stages use a source snapshot from one checkout, in clean Jenkins
workspaces. The known order-sensitive browser test runs in a separate pytest
process, with its assertions unchanged. Other automated tests are run in the
main pytest invocation. Native interactive installation and Engine DJ live
checks remain manual; the CI job does not install software on the agents.

A draft for the same version and revision may be resumed; matching assets are
retained and mismatching assets in that draft may be replaced. A published
release or a tag pointing to a different commit is never intentionally
modified. If a release needs a different commit, handle the old draft/tag in
GitHub explicitly rather than moving tags automatically.

Release notes are read from `ReleaseNotes/v<version>.md`. Update release notes
and changelog as appropriate before a Release build. The artifact manifest
`ci-release.json` is archived in Jenkins and records the source commit and
SHA256 hashes. The manifest is not uploaded to GitHub.
