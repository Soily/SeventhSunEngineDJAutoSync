# Windows PowerShell regression tests of the actual pure navigation functions.
# Load only their AST function definitions, without initializing Windows OCR.
$ErrorActionPreference = 'Stop'
$path = Join-Path (Split-Path $PSScriptRoot -Parent) 'src\engine_dj_auto_sync\windows\Find-PlaylistTarget.ps1'
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($path,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$names = @('Confirm-NavigationMode','Find-ChildInView','Find-DirectChild','Find-HierarchyTarget','Resolve-OcrSpacing','Same-TreeRow','Same-TreeView','Find-ScrollOverlap','Get-PageNotches','Get-PageOverlap','Scroll-TreePage','Find-UniqueTreeRow','Find-ExpandedChild','Get-BranchAnchors','Find-BranchScrollOverlap','Get-BranchPageStart')
foreach ($fn in $ast.FindAll({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst]},$false)) {
    if ($fn.Name -in $names) { . ([scriptblock]::Create($fn.Extent.Text)) }
}
function New-Row($name,$x,$y) { [pscustomobject]@{Name=$name;Raw=$name;X=$x;Y=$y} }
function Assert-True($condition,$message) { if (-not $condition) { throw "FAIL: $message" }; Write-Host "PASS: $message" }
$before = @((New-Row 'Alpha' 40 100),(New-Row 'Beta' 40 120),(New-Row 'Gamma' 60 140),(New-Row 'Last clipped' 60 160))
$after = @((New-Row 'Alpha' 42 60),(New-Row 'Beta' 39 80),(New-Row 'Gamma' 61 101),(New-Row 'Next' 60 140))
$overlap = Find-ScrollOverlap $before $after
Assert-True ($null -ne $overlap -and $overlap.First.Name -ceq 'Alpha' -and $overlap.Last.Name -ceq 'Gamma') 'Overlap survives OCR X jitter and missing last row'
$after = @((New-Row 'Alpha' 40 60),(New-Row 'Beta' 40 100),(New-Row 'Gamma' 60 101))
Assert-True ($null -eq (Find-ScrollOverlap $before $after)) 'Reject inconsistent scroll translations'
$after = @((New-Row 'Alpha' 40 60),(New-Row 'Alpha' 40 80),(New-Row 'Beta' 40 100))
Assert-True ($null -eq (Find-ScrollOverlap $before $after)) 'Reject ambiguous overlap'
$after = @((New-Row 'Alpha' 41 101),(New-Row 'Beta' 39 120),(New-Row 'Gamma' 60 141),(New-Row 'Last clipped' 60 160))
Assert-True (Same-TreeView $before $after) 'Stationary viewport tolerates pixel jitter'
$script:scrolls = 0
function Read-OcrRows([int]$enginePid) { New-Row 'Unrelated' 40 100 }
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $script:scrolls++
    if ($delta -ne -120) { throw 'Expected downward search first' }
    if ($script:scrolls -eq 1) { return @(New-Row 'Unreadable sibling' 40 100) }
    return @(New-Row 'Exact target' 40 100)
}
$hit = Find-UniqueTreeRow 1 'Exact target' 5 @(-120,120)
Assert-True ($hit.Name -ceq 'Exact target' -and $script:scrolls -eq 2) 'Unique target search does not require continuous sibling OCR'
function Read-OcrRows([int]$enginePid) { (New-Row 'Exact target' 40 100); (New-Row 'Exact target' 40 120) }
$rejected = $false
try { $null = Find-UniqueTreeRow 1 'Exact target' 5 } catch { $rejected = $_.Exception.Message -like '*Ambiguous visible playlist*' }
Assert-True $rejected 'Reject duplicate visible target names'
# The unique child can be located despite missing/shifted parent OCR.
function Read-OcrRows([int]$enginePid) { New-Row 'Exact target' 60 140 }
$parent = New-Row 'Parent' 40 100
$parentNode = [pscustomobject]@{children=@('Exact target')}
$child = [pscustomobject]@{name='Exact target';unique=$true}
$hit = Find-ExpandedChild 1 $parent $parentNode $child 5
Assert-True ($hit.Name -ceq 'Exact target') 'Unique child survives parent OCR change after expansion'
function Read-OcrRows([int]$enginePid) { New-Row 'Exact target' 40 140 }
$rejected = $false
try { $null = Find-ExpandedChild 1 $parent $parentNode $child 5 } catch { $rejected = $_.Exception.Message -like '*unexpected indentation*' }
Assert-True $rejected 'Reject unique child at parent indentation'
$child.unique = $false
$rejected = $false
try { $null = Find-ExpandedChild 1 $parent $parentNode $child 5 } catch { $rejected = $_.Exception.Message -like '*Parent row changed*' }
Assert-True $rejected 'Ambiguous child still requires verified parent'

$rootNode = [pscustomobject]@{ name='NAS Music'; unique=$true; space_unique=$true }
$sample = @((New-Row 'NASMusic' 89 678),(New-Row 'NAS-Music' 104 712))
Resolve-OcrSpacing $sample @($rootNode)
Assert-True ($sample[0].Name -ceq 'NAS Music' -and $sample[0].Raw -ceq 'NASMusic') 'Restore missing space and retain raw text'
Assert-True ($sample[1].Name -ceq 'NAS-Music') 'Keep hyphenated child separate'
$ambiguous = @((New-Row 'NASMusic' 89 678),(New-Row 'NAS Music' 89 712))
$rejected = $false
try { Resolve-OcrSpacing $ambiguous @($rootNode) } catch { $rejected = $_.Exception.Message -like 'Ambiguous visible playlist*' }
Assert-True $rejected 'Reject two possible visible targets'
$rootNode.space_unique = $false
Resolve-OcrSpacing $ambiguous @($rootNode)
Assert-True ($ambiguous[0].Name -ceq 'NASMusic') 'Database collision disables spacing fallback'
$rootNode.space_unique = $true
$branch = [pscustomobject]@{ name='NAS-Music'; unique=$true; space_unique=$true }
$script:pathNodes = @($rootNode,$branch)
function Read-OcrRows([int]$enginePid) {
    if ($script:PlaylistScale -ne 2) { return @(New-Row 'Unrelated' 40 100) }
    $sampleRows = @((New-Row 'nasMusic' 40 100),(New-Row 'NAS-Music' 60 140))
    Resolve-OcrSpacing $sampleRows $script:pathNodes
    return $sampleRows
}
$hit = Find-HierarchyTarget 1 $script:pathNodes 5
Assert-True ($hit.Name -ceq 'NAS-Music' -and $script:PlaylistScale -eq 2) 'Use alternate scale and retain it for delivery'
$hit = Find-HierarchyTarget 1 @($rootNode) 5
Assert-True ($hit.Name -ceq 'NAS Music' -and $hit.X -eq 40) 'Restore case and spaces without merging child'
function Read-OcrRows([int]$enginePid) { New-Row 'Other' 30 100 }
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) { throw 'Window lost focus' }
$rejected = $false
try { $null = Find-HierarchyTarget 1 $script:pathNodes 5 } catch { $rejected = $_.Exception.Message -eq 'Window lost focus' }
Assert-True $rejected 'Preserve the actual navigation error'
$script:PlaylistScale = 3
function Read-OcrRows([int]$enginePid) {
    New-Row 'NAS Music' 40 100
    if ($script:PlaylistScale -eq 2) { New-Row 'NAS-Music' 60 140 }
}
$hit = Find-DirectChild 1 (New-Row 'NAS Music' 40 100) $rootNode $branch 5
Assert-True ($hit.Name -ceq 'NAS-Music' -and $script:PlaylistScale -eq 2) 'Child can require a different scale from its visible parent'
function Read-OcrRows([int]$enginePid) { New-Row 'NAS-Music' 40 140 }
$hit = Find-ChildInView 1 (New-Row 'NAS Music' 40 100) $branch
Assert-True (!$hit -and $script:PlaylistScale -eq 2) 'Restore parent scale when no indented child matches'
function Read-OcrRows([int]$enginePid) {
    New-Row 'Other' 40 100
    New-Row 'Techno' 60 120
    New-Row 'AutoSync Test' 40 140
    New-Row 'House' 60 160
    New-Row 'Techno' 60 180
}
$nodes = @([pscustomobject]@{name='AutoSync Test';unique=$true;children=@('House','Techno')},
           [pscustomobject]@{name='Techno';unique=$false})
$hit = Find-HierarchyTarget 1 $nodes 5
Assert-True ($hit.Y -eq 180) 'Resolve Techno inside AutoSync Test despite identical title in Other'
# A misread first sibling must not block a verified, scrollable branch.
$parent = New-Row 'Parent' 40 100
$parentNode = [pscustomobject]@{children=@('First artist','Second artist','Third artist','Fourth artist','Target')}
$child = [pscustomobject]@{name='Target';unique=$false}
function Read-OcrRows([int]$enginePid) {
    New-Row 'Parent' 40 100
    New-Row 'F1rst artlst' 60 120
    New-Row 'Second artist' 61 140
    New-Row 'Third artist' 60 160
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    New-Row 'Second artist' 60 100
    New-Row 'Third artist' 61 120
    New-Row 'Fourth artist' 60 140
    New-Row 'Target' 60 160
}
$hit = Find-ExpandedChild 1 $parent $parentNode $child 5
Assert-True ($hit.Name -ceq 'Target') 'Misread first sibling does not block scrolling within a verified branch'
function Read-OcrRows([int]$enginePid) {
    New-Row 'Parent' 40 100
    New-Row 'Misread' 60 120
    New-Row 'Target' 80 140
    New-Row 'Other parent' 40 160
    New-Row 'Second artist' 60 180
    New-Row 'Target' 60 200
}
$rejected = $false
try { $null = Find-ExpandedChild 1 $parent $parentNode $child 5 } catch { $rejected = $_.Exception.Message -like '*direct-child indentation*' }
Assert-True $rejected 'Do not infer depth from another branch or a grandchild'
# Simulate a long list, three rows per wheel notch, with 17 visible rows.
# Exercise the real search in both directions and ensure the first search
# reaches an entry near the end without reversing or reading every notch.
$script:treePosition=0; $script:wheelCalls=0; $script:fastCalls=0
$script:directionsSeen=@()
function Read-OcrRows([int]$enginePid) {
    for ($i=0; $i -lt 17; $i++) { New-Row ('Artist {0:D3}' -f ($script:treePosition+$i)) 60 (100+20*$i) }
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $script:wheelCalls++
    $script:directionsSeen += [Math]::Sign($delta)
    if ([Math]::Abs($delta) -gt 120) { $script:fastCalls++ }
    $script:treePosition = [int][Math]::Max(0,[Math]::Min(239,$script:treePosition-3*($delta/120)))
    return @(Read-OcrRows $enginePid)
}
$hit=Find-UniqueTreeRow 1 'Artist 250' 600 @(-120,120)
Assert-True ($hit.Name -ceq 'Artist 250' -and $script:fastCalls -gt 0 -and $script:wheelCalls -lt 35 -and $script:directionsSeen -notcontains 1) 'Reach end of a 256-row list using overlapping pages without reversing'
$script:wheelCalls=0; $script:fastCalls=0; $script:directionsSeen=@()
$hit=Find-UniqueTreeRow 1 'Artist 005' 600 @(120,-120)
Assert-True ($hit.Name -ceq 'Artist 005' -and $script:fastCalls -gt 0 -and $script:wheelCalls -lt 35 -and $script:directionsSeen -notcontains -1) 'Adaptive pages also work upward'
# Simulate a stale first frame after a wheel event; the next read is fresh.
$script:treePosition=0
$script:wheelCalls=0
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $script:wheelCalls++
    $script:treePosition += 3
    return $rows
}
$state=@{Notches=1;Maximum=4}
$next=@(Scroll-TreePage 1 @(Read-OcrRows 1) -120 $state)
Assert-True ($next[0].Name -ceq 'Artist 003' -and $script:wheelCalls -eq 1 -and $state.Notches -gt 1) 'Re-read stale scroll frame without reversing or sending a second wheel event'
# Unexpected wheel acceleration: a fast step jumps beyond the old viewport.
$script:treePosition=0
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $step = if ([Math]::Abs($delta) -gt 120) { 21 } else { 6 }
    $script:treePosition = [int][Math]::Max(0,$script:treePosition-[Math]::Sign($delta)*$step)
    return @(Read-OcrRows $enginePid)
}
$state=@{Notches=3;Maximum=4}
$before=@(Read-OcrRows 1)
$next=@(Scroll-TreePage 1 $before -120 $state)
Assert-True ($null -ne (Find-ScrollOverlap $before $next) -and $state.Notches -eq 1 -and $state.Maximum -eq 1) 'Recover a large wheel jump with overlapping single steps'
# Nonunique names must remain inside the proven branch during fast scrolling.
$script:treePosition=0; $script:wheelCalls=0; $script:fastCalls=0
function Read-OcrRows([int]$enginePid) {
    for ($i=0; $i -lt 17; $i++) {
        $index=$script:treePosition+$i
        if ($index -eq 0) { New-Row 'Parent' 40 (100+20*$i) }
        else { New-Row ('Artist {0:D3}' -f $index) 60 (100+20*$i) }
    }
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $script:wheelCalls++
    if ([Math]::Abs($delta) -gt 120) { $script:fastCalls++ }
    $script:treePosition = [int][Math]::Max(0,[Math]::Min(240,$script:treePosition-3*($delta/120)))
    return @(Read-OcrRows $enginePid)
}
$parent=New-Row 'Parent' 40 100
$parentNode=[pscustomobject]@{children=@(1..256 | ForEach-Object {'Artist {0:D3}' -f $_})}
$child=[pscustomobject]@{name='Artist 250';unique=$false}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 600
Assert-True ($hit.Name -ceq 'Artist 250' -and $script:fastCalls -gt 0 -and $script:wheelCalls -lt 35) 'Accelerate long nonunique child searches within the confirmed branch'
# A wheel setting of just one row per notch must still move almost a page.
$script:treePosition=0; $script:wheelCalls=0; $script:fastCalls=0
function Read-OcrRows([int]$enginePid) {
    for ($i=0; $i -lt 17; $i++) { New-Row ('Artist {0:D3}' -f ($script:treePosition+$i)) 60 (100+20*$i) }
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $script:wheelCalls++
    if ([Math]::Abs($delta) -gt 480) { $script:fastCalls++ }
    $script:treePosition = [int][Math]::Max(0,[Math]::Min(239,$script:treePosition-$delta/120))
    return @(Read-OcrRows $enginePid)
}
$hit=Find-UniqueTreeRow 1 'Artist 250' 600 @(-120,120)
Assert-True ($hit.Name -ceq 'Artist 250' -and $script:fastCalls -gt 0 -and $script:wheelCalls -lt 35) 'Measure the actual page size rather than cap at four notches'
$script:NavigationModeFile = [IO.Path]::GetTempFileName()
try {
    Set-Content -LiteralPath $script:NavigationModeFile -Value '{"mode":"automatic"}'
    Confirm-NavigationMode
    Set-Content -LiteralPath $script:NavigationModeFile -Value '{"mode":"paused"}'
    $rejected=$false
    try { Confirm-NavigationMode } catch { $rejected=$_.Exception.Message -like '*Mode changed*' }
    Assert-True $rejected 'Pause remains effective during long navigation'
} finally {
    Remove-Item -LiteralPath $script:NavigationModeFile -Force
    $script:NavigationModeFile=$null
}
# Missing unrelated OCR rows must not interrupt a database-anchored branch.
$parent=New-Row 'Parent' 40 100
$parentNode=[pscustomobject]@{children=@('Alpha','Bravo','Target','Zulu');unique_children=@('Alpha','Bravo','Zulu')}
$child=[pscustomobject]@{name='Target';unique=$false}
function Read-OcrRows([int]$enginePid) {
    New-Row 'Parent' 40 100
    New-Row 'Alpha' 60 120
    New-Row 'Target' 60 160
    New-Row 'Zulu' 60 180
    New-Row 'Outside' 40 200
}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 5
Assert-True ($hit.Y -eq 160) 'Missing unrelated OCR row is bridged by a unique direct child'
function Read-OcrRows([int]$enginePid) {
    New-Row 'Parent' 40 100
    New-Row 'Bravo' 60 140
    New-Row 'Target' 60 160
    New-Row 'Zulu' 60 180
    New-Row 'Outside' 40 200
}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 5
Assert-True ($hit.Y -eq 160) 'Missing first OCR child does not prevent depth determination'
function Read-OcrRows([int]$enginePid) {
    New-Row 'Parent' 40 100
    New-Row 'Alpha' 60 120
    New-Row 'Other parent' 40 140
    New-Row 'Target' 60 180
    New-Row 'Other artist' 60 200
}
$rejected=$false
try { $null=Find-ExpandedChild 1 $parent $parentNode $child 5 } catch { $rejected=$_.Exception.Message -like '*End of parent subtree*' }
Assert-True $rejected 'Do not bridge a visible parent boundary to a duplicate title'
function Read-OcrRows([int]$enginePid) {
    New-Row 'Parent' 40 100
    New-Row 'Alpha' 60 120
    New-Row 'Target' 60 160
    New-Row 'Other artist' 60 180
}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 5 -VisibleOnly
Assert-True (!$hit) 'An unanchored gap does not authorize an ambiguous target'
# Exercise real paging with a permanently omitted unrelated OCR row per page.
$script:treePosition=0; $script:wheelCalls=0
$parent=New-Row 'Parent' 40 100
$parentNode=[pscustomobject]@{
    children=@(1..256 | ForEach-Object {'Artist {0:D3}' -f $_})
    unique_children=@(1..256 | Where-Object {$_ -ne 250} | ForEach-Object {'Artist {0:D3}' -f $_})
}
$child=[pscustomobject]@{name='Artist 250';unique=$false}
function Read-OcrRows([int]$enginePid) {
    for ($i=0; $i -lt 17; $i++) {
        $index=$script:treePosition+$i
        if ($index -eq 0) { New-Row 'Parent' 40 (100+20*$i) }
        elseif ($index % 11 -ne 4 -or $index -eq 250) {
            New-Row ('Artist {0:D3}' -f $index) 60 (100+20*$i)
        }
    }
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $script:wheelCalls++
    $script:treePosition=[int][Math]::Max(0,[Math]::Min(240,$script:treePosition-3*($delta/120)))
    return @(Read-OcrRows $enginePid)
}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 600
Assert-True ($hit.Name -ceq 'Artist 250' -and $script:wheelCalls -lt 40) 'Search long branch across recurring missing OCR rows'
# One exact unique sibling is enough to identify a real scroll translation.
$parentNode=[pscustomobject]@{children=@('Alpha','Bravo','Target','Zulu');unique_children=@('Alpha','Bravo','Zulu')}
$before=@((New-Row 'Alpha' 60 120),(New-Row 'Bravo' 60 140),(New-Row 'Unrelated OCR' 60 160))
$after=@((New-Row 'Bravo' 61 100),(New-Row 'Changed OCR' 60 120),(New-Row 'Target' 60 140))
$overlap=Get-PageOverlap $before $after -120 @{ParentNode=$parentNode;DepthX=60}
Assert-True ($overlap.Last.Name -ceq 'Bravo' -and $overlap.Delta -eq 40) 'A unique database sibling restores overlap despite other changed OCR captions'
$after=@((New-Row 'Alpha' 60 80),(New-Row 'Bravo' 60 120))
Assert-True ($null -eq (Find-BranchScrollOverlap $before $after $parentNode 60)) 'Reject contradictory movement of unique siblings'
$after=@((New-Row 'Bravo' 60 100),(New-Row 'Bravo' 60 120))
Assert-True ($null -eq (Find-BranchScrollOverlap $before $after $parentNode 60)) 'Do not recover overlap from a duplicated anchor'
# Real branch search after losing all shared captions: the new viewport
# independently contains the requested child beside an exact database sibling.
$script:treePosition=0; $script:wheelCalls=0
$parent=New-Row 'Parent' 40 100
$child=[pscustomobject]@{name='Target';unique=$false}
function Read-OcrRows([int]$enginePid) {
    if ($script:treePosition -eq 0) {
        New-Row 'Parent' 40 100
        New-Row 'Alpha' 60 120
        New-Row 'Bravo' 60 140
    } else {
        New-Row 'Target' 60 100
        New-Row 'Zulu' 60 120
        New-Row 'Outside' 40 140
    }
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    $script:wheelCalls++
    $script:treePosition=1
    return @(Read-OcrRows $enginePid)
}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 5
Assert-True ($hit.Name -ceq 'Target' -and $script:wheelCalls -eq 1) 'Re-anchor a changed viewport without restarting the branch search'
$rows=@((New-Row 'Target' 60 100),(New-Row 'Other parent' 40 120),(New-Row 'Zulu' 60 140))
$start=Get-BranchPageStart $rows $parentNode 40 60 20
Assert-True ($start.Name -ceq 'Zulu') 'Do not re-anchor through a visible parent boundary'
$rows=@((New-Row 'Target' 60 100),(New-Row 'Zulu' 60 140))
$start=Get-BranchPageStart $rows $parentNode 40 60 20
Assert-True ($start.Name -ceq 'Zulu') 'Do not re-anchor backwards through an unreadable gap'
$rows=@((New-Row 'Target' 60 100),(New-Row 'Foreign' 60 120))
Assert-True ($null -eq (Get-BranchPageStart $rows $parentNode 40 60 20)) 'A viewport without a unique database sibling cannot re-establish an ambiguous branch'
# Recovery must also continue searching when the next page has only a
# known sibling, not the requested target yet.
$script:treePosition=0; $script:wheelCalls=0
$parentNode=[pscustomobject]@{children=@('Alpha','Bravo','Charlie','Delta','Target','Zulu');unique_children=@('Alpha','Bravo','Charlie','Delta','Zulu')}
function Read-OcrRows([int]$enginePid) {
    if ($script:treePosition -eq 0) {
        New-Row 'Parent' 40 100
        New-Row 'Alpha' 60 120
        New-Row 'Bravo' 60 140
    } elseif ($script:treePosition -eq 1) {
        New-Row 'Charlie' 60 100
        New-Row 'Delta' 60 120
    } else {
        New-Row 'Delta' 60 100
        New-Row 'Target' 60 120
        New-Row 'Zulu' 60 140
    }
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    if ($delta -ge 0) { throw 'Unexpected reverse after re-anchoring' }
    $script:wheelCalls++
    $script:treePosition++
    return @(Read-OcrRows $enginePid)
}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 5
Assert-True ($hit.Name -ceq 'Target' -and $script:wheelCalls -eq 2) 'Continue downward across independently anchored pages before the target appears'
# Do not reverse a fast wheel event merely because OCR lost its overlap.
$script:wheelCalls=0; $script:treePosition=0
$parentNode=[pscustomobject]@{name='Parent';children=@('Alpha','Bravo','Charlie','Delta','Target');unique_children=@('Alpha','Bravo','Charlie','Delta')}
$before=@((New-Row 'Alpha' 60 100),(New-Row 'Bravo' 60 120))
function Read-OcrRows([int]$enginePid) {
    New-Row 'Charlie' 60 100
    New-Row 'Delta' 60 120
    New-Row 'Target' 60 140
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    if ($delta -ge 0) { throw 'Unexpected reverse despite known branch' }
    $script:wheelCalls++
    return @(Read-OcrRows $enginePid)
}
$state=@{Notches=3;Maximum=10;ParentNode=$parentNode;ParentX=40;DepthX=60;Pitch=20}
$next=@(Scroll-TreePage 1 $before -120 $state)
Assert-True ($script:wheelCalls -eq 1 -and $next[-1].Name -ceq 'Target' -and $state.Notches -eq 1) 'Keep a newly anchored page instead of reversing a fast scroll'
$script:wheelCalls=0
$state=@{Notches=3;Maximum=10;TargetName='Target'}
$next=@(Scroll-TreePage 1 $before -120 $state)
Assert-True ($script:wheelCalls -eq 1 -and $next[-1].Name -ceq 'Target') 'Never scroll away from a globally unique target on the new page'
# The target is misread on the first frame and becomes readable inside the
# overlapping region on the next; it must not be skipped as an old row.
$script:treePosition=0; $script:wheelCalls=0
$parent=New-Row 'Parent' 40 100
$child=[pscustomobject]@{name='Target';unique=$false}
function Read-OcrRows([int]$enginePid) {
    if ($script:treePosition -eq 0) {
        New-Row 'Parent' 40 100
        New-Row 'Alpha' 60 120
        New-Row 'Targel' 60 140
        New-Row 'Bravo' 60 160
        New-Row 'Charlie' 60 180
    } else {
        New-Row 'Alpha' 60 100
        New-Row 'Target' 60 120
        New-Row 'Bravo' 60 140
        New-Row 'Charlie' 60 160
        New-Row 'Delta' 60 180
    }
}
function Scroll-Tree([int]$enginePid,$rows,[int]$delta) {
    if ($delta -ge 0 -or $script:wheelCalls -gt 0) { throw 'Skipped recovered target' }
    $script:wheelCalls++
    $script:treePosition=1
    return @(Read-OcrRows $enginePid)
}
$hit=Find-ExpandedChild 1 $parent $parentNode $child 5
Assert-True ($hit.Name -ceq 'Target' -and $script:wheelCalls -eq 1) 'Recheck overlapping rows when OCR recovers the target'
Write-Host 'Playlist navigation tests passed.'
