# Installs the print farm plugin into OrcaSlicer 2.5.1 on Windows.
#
# Double-click install-windows.cmd next to this file, or run:
#   powershell -ExecutionPolicy Bypass -File install-windows.ps1 [-Uninstall] [-Yes] [-DataDir <folder>]
#
# It runs two ways from this one file (README.md in this folder, "One file to
# download"): from the repository, with print_farm.py in the folder above; and
# out of the file a member downloads from Studio Manager, which holds
# install-windows.cmd, this script and the plugin. Then install-windows.cmd
# names that file in PRINT_FARM_BUNDLE, and the plugin is read from its end.
#
# With OrcaSlicer closed, it does what would otherwise be four steps inside
# OrcaSlicer: install the plugin, switch it on, approve its permissions, and
# tick Preferences > Developer > "Use printer agents instead of print hosts".
# OrcaSlicer reads these files when it starts. It lets no plugin write the two
# files that hold the approvals and the preference (.install_state.json and
# OrcaSlicer.conf), and it rewrites its settings file while it runs, so this
# must happen from outside, while OrcaSlicer is closed.
#
# The file formats written here are OrcaSlicer 2.5.1's own and undocumented
# (src/slic3r/plugin/PluginFsUtils.cpp write_install_state, and
# src/libslic3r/AppConfig.cpp write_config_file). A later OrcaSlicer may change
# them. The settings file is backed up first.

[CmdletBinding()]
param(
    [string]$DataDir = (Join-Path $env:APPDATA 'OrcaSlicer'),
    [switch]$Uninstall,
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
$PluginFile = 'print_farm.py'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Bundle = $env:PRINT_FARM_BUNDLE
$PluginsDir = Join-Path $DataDir 'orca_plugins'
# OrcaSlicer's own install names the folder after the whole file name
# (PluginLoader.cpp:79-84). Using the same name means a later install from
# OrcaSlicer's Plugins window replaces this one instead of adding a second.
$Target = Join-Path $PluginsDir $PluginFile
$Conf = Join-Path $DataDir 'OrcaSlicer.conf'
$Backup = "$Conf.before-print-farm"
$Utf8 = New-Object System.Text.UTF8Encoding($false)

function Stop-WithMessage([string]$Text) {
    Write-Host ''
    Write-Host $Text -ForegroundColor Yellow
    Write-Host ''
    exit 1
}

# The folder Python's tempfile.gettempdir() returns in this user's session:
# the first of TMPDIR, TEMP and TMP that names an existing folder. The plugin
# asks to read <that>/orcaslicer_model/*, and OrcaSlicer matches the exact
# spelling first (fs_grant_covers in PluginAuditManager.cpp), so it must be the same.
# The value is used as it is written: Python keeps a short name such as
# RUNNER~1 in it, and [IO.Path]::GetFullPath in Windows PowerShell would spell
# it out in full, which is then a different text.
function Get-PythonTempDir {
    foreach ($name in 'TMPDIR', 'TEMP', 'TMP') {
        $value = [Environment]::GetEnvironmentVariable($name)
        if ($value -and (Test-Path -LiteralPath $value -PathType Container)) {
            return $value.Replace('/', '\').TrimEnd('\')
        }
    }
    return $env:LOCALAPPDATA + '\Temp'
}

# The plugin file's bytes, installed exactly as they are found: after the
# marker line at the end of the downloaded file (CRLF line endings, like the
# rest of that file), else from the folder above, as in the repository (with
# whatever line endings the checkout has). Python reads either. The marker is
# searched as bytes, each read as one character, so nothing is re-encoded.
function Get-PluginBytes {
    if (-not $Bundle) {
        $source = Join-Path (Split-Path -Parent $Here) $PluginFile
        if (-not (Test-Path -LiteralPath $source)) { Stop-WithMessage "Cannot find $PluginFile next to this installer's folder." }
        return ,[IO.File]::ReadAllBytes($source)
    }
    $latin1 = [Text.Encoding]::GetEncoding(28591)
    $text = $latin1.GetString([IO.File]::ReadAllBytes($Bundle))
    $marker = "`n::==== $PluginFile ====`r`n"
    $at = $text.IndexOf($marker, [StringComparison]::Ordinal)
    if ($at -lt 0) { Stop-WithMessage 'This download is incomplete. Download it again from Studio Manager.' }
    return ,$latin1.GetBytes($text.Substring($at + $marker.Length))
}

# The settings file is JSON, then a newline, then "# MD5 checksum <HEX>". The
# checksum is of the JSON with LF line endings, up to its closing brace
# (AppConfig.cpp:741-775, 1380-1388). On Windows a wrong checksum is only
# logged, but a correct one keeps OrcaSlicer's log clean.
function Read-OrcaConf([string]$Path) {
    $text = [IO.File]::ReadAllText($Path, $Utf8).Replace("`r`n", "`n")
    $end = $text.LastIndexOf('}')
    if ($end -lt 0) { Stop-WithMessage "OrcaSlicer's settings file looks damaged: $Path" }
    return $text.Substring(0, $end + 1)
}

function Write-OrcaConf([string]$Path, [string]$Json) {
    $md5 = [System.Security.Cryptography.MD5]::Create()
    $hash = ($md5.ComputeHash($Utf8.GetBytes($Json)) | ForEach-Object { $_.ToString('X2') }) -join ''
    $body = ($Json + "`n# MD5 checksum " + $hash + "`n").Replace("`n", "`r`n")
    $temporary = "$Path.print-farm-new"
    [IO.File]::WriteAllText($temporary, $body, $Utf8)
    Move-Item -LiteralPath $temporary -Destination $Path -Force
}

# --- checks -------------------------------------------------------------------

if (Get-Process -Name 'orca-slicer' -ErrorAction SilentlyContinue) {
    Stop-WithMessage 'Close OrcaSlicer first, then run this again.'
}

if ($Uninstall) {
    if (Test-Path -LiteralPath $Target) {
        Remove-Item -LiteralPath $Target -Recurse -Force
        Write-Host 'Removed the plugin from OrcaSlicer.'
    } else {
        Write-Host 'The plugin is not installed.'
    }
    # The plugin's storage folder, named after the file's stem (PluginLoader.cpp:88,
    # PluginManager.cpp:603): its sign-in token, kept printer list and log go with it.
    $Storage = Join-Path $PluginsDir ('plugin_data\' + [IO.Path]::GetFileNameWithoutExtension($PluginFile))
    if (Test-Path -LiteralPath $Storage) {
        Remove-Item -LiteralPath $Storage -Recurse -Force
        Write-Host 'Removed its saved data, including the stored sign-in.'
    }
    # The settings backup dates from the first install. Kept any longer, it
    # would only invite someone to put very old settings back.
    if (Test-Path -LiteralPath $Backup) { Remove-Item -LiteralPath $Backup -Force }
    Write-Host 'The presets it wrote and the "Use printer agents" setting are left as they are.'
    exit 0
}

$PluginBytes = Get-PluginBytes
if (-not (Test-Path -LiteralPath $Conf)) {
    Stop-WithMessage 'Open OrcaSlicer once and finish its setup, adding a Bambu Lab printer. Then close it and run this again.'
}

$json = Read-OrcaConf $Conf
if ($json -notmatch '"vendor"\s*:\s*"BBL"') {
    Stop-WithMessage 'Add a Bambu Lab printer in OrcaSlicer first (any model). Then close OrcaSlicer and run this again.'
}
# OrcaSlicer 2.5.1 always saves this setting, as true or false (AppConfig.cpp).
$json = [regex]::Replace($json, '("use_printer_agents"\s*:\s*)false', '${1}true')
if ($json -notmatch '"use_printer_agents"\s*:\s*true') { Stop-WithMessage 'This needs OrcaSlicer 2.5.1 or later. Open it once, close it, then run this again.' }

# The plugin's own settings, read from the plugin file, so that the name and
# the approvals written here are exactly its own.
$code = $Utf8.GetString($PluginBytes)
if ($code -notmatch '(?m)^#\s*name\s*=\s*"([^"]+)"') { Stop-WithMessage 'Cannot read the name from the plugin file.' }
$PluginName = $Matches[1]
if ($code -notmatch '(?m)^STUDIO_MANAGER\s*=\s*"([^"]+)"') { Stop-WithMessage 'Cannot read STUDIO_MANAGER from the plugin file.' }
$StudioManager = $Matches[1]
if ($code -notmatch '(?m)^SIGN_IN_PORT\s*=\s*(\d+)') { Stop-WithMessage 'Cannot read SIGN_IN_PORT from the plugin file.' }
$SignInPort = $Matches[1]
if ($code -notmatch '(?m)^#\s*version\s*=\s*"([^"]+)"') { Stop-WithMessage 'Cannot read the version from the plugin file.' }
$Version = $Matches[1]

if ($StudioManager -notmatch '^(https?)://([^/:?#]+)') { Stop-WithMessage "STUDIO_MANAGER is not an http or https address: $StudioManager" }
# OrcaSlicer records a network= request as scheme://host (PluginAuditManager.cpp:290-311).
$NetworkGrant = $Matches[1].ToLower() + '://' + $Matches[2].ToLower()
# On Windows the plugin opens its three browser addresses with os.startfile,
# which OrcaSlicer checks as the address itself.
$ProcessGrants = @("http://127.0.0.1:$SignInPort/sign-in", ($StudioManager.TrimEnd('/') + '/print-farm/reserve/'), ($StudioManager.TrimEnd('/') + '/print-farm/set-up-orcaslicer/'))
$ReadGrant = (Get-PythonTempDir).Replace('\', '/') + '/orcaslicer_model/*'

# --- consent ------------------------------------------------------------------

Write-Host ''
Write-Host "Install $PluginName $Version into OrcaSlicer" -ForegroundColor Cyan
Write-Host ''
Write-Host 'This adds the plugin and switches it on. It allows the plugin to:'
Write-Host "  - talk to Studio Manager at $NetworkGrant"
Write-Host '  - listen on this computer only (127.0.0.1), for the sign-in and the camera'
Write-Host '  - open three addresses in your web browser: to sign in, to reserve a printer, and to get a newer plugin'
Write-Host '  - read the file OrcaSlicer slices, to send it to the printer'
Write-Host '  - run in the background'
Write-Host 'OrcaSlicer would normally ask you this itself. Installed this way, it will not ask.'
Write-Host ''
Write-Host 'It also turns on Preferences > Developer > "Use printer agents instead of print hosts".'
Write-Host "OrcaSlicer's settings file is backed up first."
Write-Host ''
if (-not $Yes) {
    $answer = Read-Host 'Continue? (y/n)'
    if ($answer -notmatch '^(y|yes)$') { Write-Host 'Nothing was changed.'; exit 1 }
}

# --- install ------------------------------------------------------------------

# Again, in case OrcaSlicer was opened while the question waited: it would save
# its own settings over this change when it closes.
if (Get-Process -Name 'orca-slicer' -ErrorAction SilentlyContinue) { Stop-WithMessage 'Close OrcaSlicer first, then run this again.' }

New-Item -ItemType Directory -Force -Path $Target | Out-Null
[IO.File]::WriteAllBytes((Join-Path $Target $PluginFile), $PluginBytes)

$state = [ordered]@{
    installed_from    = 'local'
    installed_version = $Version
    plugin_name       = $PluginName
    enabled           = $true
    permissions       = [ordered]@{
        fs_read        = @($ReadGrant)
        fs_readwrite   = @()
        network_http   = @($NetworkGrant)
        network_socket = @('127.0.0.1')
        process        = $ProcessGrants
        threading      = $true
        events         = @()
        full_access    = $false
    }
    capabilities      = @()
}
[IO.File]::WriteAllText((Join-Path $Target '.install_state.json'), ($state | ConvertTo-Json -Depth 5), $Utf8)

if (-not (Test-Path -LiteralPath $Backup)) { Copy-Item -LiteralPath $Conf -Destination $Backup }
Write-OrcaConf $Conf $json

Write-Host ''
Write-Host 'Done. Open OrcaSlicer.' -ForegroundColor Green
Write-Host 'Your web browser opens once so you can sign in. The print farm printers appear by themselves.'
Write-Host "Settings backup, from the first install: $Backup"
Write-Host ''
exit 0
