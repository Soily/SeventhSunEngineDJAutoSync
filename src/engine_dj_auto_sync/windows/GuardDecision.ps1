# Decisions are directory entries in a fresh per-operation guard directory.
# No reply content is opened while Windows is publishing a rename or write.
function Wait-GuardDecision([string]$request, [DateTime]$deadline, [string]$label) {
    while ($true) {
        $denied = [IO.Directory]::Exists("$request.stop")
        $approved = [IO.Directory]::Exists("$request.ok")
        if ($denied) { throw "$label cancelled." }
        if ($approved) { return }
        if ([DateTime]::UtcNow -ge $deadline) { throw "$label timeout." }
        Start-Sleep -Milliseconds 50
    }
}
