# Native inline editor workflow, independent of UI Automation control type.
# The caller has already resolved the playlist and verified its Rename menu.
function Invoke-VerifiedRenameEditor {
    param([string]$Old,[string]$New,[scriptblock]$Check,[scriptblock]$Read,
          [scriptblock]$Replace,[scriptblock]$Verify,[scriptblock]$Commit)
    & $Check
    if (!(& $Read $Old)) { throw 'Rename editor did not return the original playlist title.' }
    & $Check
    & $Replace $New
    & $Check
    if (!(& $Read $New)) { throw 'Rename editor did not return the new playlist title.' }
    & $Verify
    & $Check
    if (!(& $Read $New)) { throw 'Rename editor text changed before commit.' }
    & $Check
    & $Commit
}
