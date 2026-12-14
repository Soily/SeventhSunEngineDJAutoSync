# Windows PowerShell regression tests of the actual pure navigation functions.
# Load only their AST function definitions, without initializing Windows OCR.
$ErrorActionPreference = 'Stop'
$path = Join-Path (Split-Path $PSScriptRoot -Parent) 'src\engine_dj_auto_sync\windows\Find-PlaylistTarget.ps1'
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($path,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$names = @('Find-ChildInView','Find-DirectChild','Find-HierarchyTarget','Resolve-OcrSpacing','Same-TreeRow','Same-TreeView','Find-ScrollOverlap','Find-UniqueTreeRow','Find-ExpandedChild')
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
Write-Host 'Playlist navigation tests passed.'
