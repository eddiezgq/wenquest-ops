<#
.SYNOPSIS
  WenQuest Ops on a Windows PC or server (ADR-0034 34b, issue #146).

.DESCRIPTION
  Checks what WenQuest Ops needs on Windows - Windows 10 2004 / 11 or Server 2022+, WSL 2 with a Linux distribution,
  Docker Desktop running with that distribution integrated - and, when something is missing, prints the steps to fix
  it in English and Chinese. It never changes Windows settings itself.
  When everything is there it copies this folder into the Linux distribution and runs the same install.sh as on Linux
  (issue #145), so the result is the same.

  检查 Windows 上装问渠需要的东西（Windows 10 2004 / 11 或 Server 2022 以上、WSL 2 和一个 Linux 发行版、Docker Desktop
  已启动并接通这个发行版），缺什么就用中英文写出能照做的步骤，不替你改系统设置。都齐了就把本文件夹复制进 Linux，
  运行和 Linux 上同一个 install.sh。

.EXAMPLE
  .\install.ps1 -CheckOnly
  .\install.ps1 -Modules quality -Company C:\wenquest\company.yaml
  .\install.ps1 -Modules quality,erp -Company company.yaml -Domain ops.example.com -Email it@example.com
#>
[CmdletBinding()]
param(
    [string]$Modules = '',            # quality, erp or quality,erp; asked by install.sh when empty
    [string]$Company = '',            # the company manifest (company.yaml); needed the first time
    [string]$Domain = 'localhost',    # localhost: this PC only, with Caddy's own certificate
    [string]$Email = '',              # with a real domain: the Let's Encrypt contact
    [string]$Distro = '',             # which WSL distribution; the default one when empty
    [ValidateSet('auto', 'en', 'zh')][string]$Lang = 'auto',
    [switch]$CheckOnly,               # only check and show what is missing
    [string[]]$More = @()             # further install.sh options, e.g. -More '--registry-token','abc'
)

$ErrorActionPreference = 'Stop'
$MinBuild = 19041                     # Windows 10 2004: the first with WSL 2

function Get-WqLang([string]$Want) {
    if ($Want -ne 'auto') { return $Want }
    if ((Get-UICulture).Name -like 'zh*') { return 'zh' }
    return 'en'
}

function Invoke-WqExe([string]$Exe, [string[]]$ArgList) {
    # one place for every outside program, so the tests can stand in for it
    $env:WSL_UTF8 = '1'               # wsl.exe answers in UTF-8 instead of UTF-16
    try {
        $out = & $Exe @ArgList 2>&1
        return [pscustomobject]@{ Code = $LASTEXITCODE; Text = (($out | ForEach-Object { "$_" }) -join "`n") -replace "`0", '' }
    } catch {
        return [pscustomobject]@{ Code = -1; Text = "$_" }
    }
}

function Get-WqWindows {
    $v = [Environment]::OSVersion.Version
    return [pscustomobject]@{ Build = $v.Build; Ok = ($v.Build -ge $MinBuild) }
}

function Get-WqWsl {
    $r = Invoke-WqExe 'wsl.exe' @('--list', '--verbose')
    $distros = @()
    if ($r.Code -eq 0) {
        foreach ($line in ($r.Text -split "`n")) {
            # "* Ubuntu-24.04    Running         2"; the header line and "docker-desktop" are not for us
            if ($line -match '^\s*(\*?)\s*(\S+)\s+(\S+)\s+(\d)\s*$' -and $Matches[2] -ne 'NAME' -and
                $Matches[2] -notlike 'docker-desktop*') {
                $distros += [pscustomobject]@{ Name = $Matches[2]; Version = [int]$Matches[4]; Default = ($Matches[1] -eq '*') }
            }
        }
    }
    return [pscustomobject]@{ Installed = ($r.Code -eq 0); Distros = $distros }
}

function Select-WqDistro($Wsl, [string]$Want) {
    $two = @($Wsl.Distros | Where-Object { $_.Version -eq 2 })
    if ($Want) { return @($two | Where-Object { $_.Name -eq $Want })[0] }
    $d = @($two | Where-Object { $_.Default })[0]
    if ($d) { return $d }
    return $two[0]
}

function Get-WqDocker([string]$DistroName) {
    $exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    $win = Invoke-WqExe 'docker.exe' @('version', '--format', '{{.Server.Version}}')
    $inLinux = $null
    $mem = 0
    if ($win.Code -eq 0 -and $DistroName) {
        $inLinux = (Invoke-WqExe 'wsl.exe' @('-d', $DistroName, '--', 'docker', 'compose', 'version')).Code -eq 0
        $m = Invoke-WqExe 'docker.exe' @('info', '--format', '{{.MemTotal}}')
        if ($m.Code -eq 0 -and $m.Text -match '^\d+$') { $mem = [math]::Floor([double]$m.Text / 1GB) }
    }
    return [pscustomobject]@{
        Installed = ((Test-Path $exe) -or $win.Code -eq 0); Running = ($win.Code -eq 0); InLinux = $inLinux; MemoryGB = $mem
    }
}

$Text = @{
    en = @{
        title       = 'WenQuest Ops - checking this Windows computer'
        ok          = 'ok'
        missing     = 'MISSING'
        windows     = 'Windows version (build {0}; need {1} or later)'
        wsl         = 'WSL (Windows Subsystem for Linux)'
        distro      = 'A Linux distribution on WSL 2'
        docker      = 'Docker Desktop installed'
        running     = 'Docker Desktop running'
        integrated  = 'Docker reachable inside {0}'
        memory      = 'Memory for containers: {0} GB (need {1} GB for {2})'
        fixwindows  = 'Update Windows: Settings > Windows Update. WSL 2 needs Windows 10 version 2004 (build 19041) or Windows 11.'
        fixwsl      = "Open PowerShell as administrator and run:`n      wsl --install -d Ubuntu-24.04`nthen restart the computer, open Ubuntu from the Start menu once and choose a Linux user name and password."
        fixdistro   = "Install Ubuntu on WSL 2 (PowerShell as administrator):`n      wsl --install -d Ubuntu-24.04`nAn existing distribution on WSL 1 can be moved with: wsl --set-version <name> 2"
        fixdocker   = "Install Docker Desktop: https://www.docker.com/products/docker-desktop/`nDuring setup keep 'Use WSL 2 instead of Hyper-V' ticked; restart when asked."
        fixrunning  = 'Start Docker Desktop from the Start menu and wait until it says Engine running.'
        fixintegr   = 'In Docker Desktop: Settings > Resources > WSL integration > turn on {0} > Apply & restart.'
        fixmemory   = "Give WSL more memory: create %UserProfile%\.wslconfig with`n      [wsl2]`n      memory={0}GB`nthen run: wsl --shutdown, and start Docker Desktop again."
        allgood     = 'Everything WenQuest Ops needs is here.'
        fixfirst    = 'Fix the items marked MISSING (steps above), then run this script again. Nothing was changed on this computer.'
        nocompany   = 'Give the company manifest the first time: -Company C:\path\company.yaml'
        copying     = 'Copying the installer into {0} (~/wenquest-ops)...'
        running_sh  = 'Running install.sh in {0}...'
        done        = 'Done. Open {0} in your browser.'
    }
    zh = @{
        title       = '问渠 WenQuest Ops：检查这台 Windows 电脑'
        ok          = '有'
        missing     = '缺'
        windows     = 'Windows 版本（内部版本 {0}；需要 {1} 以上）'
        wsl         = 'WSL（适用于 Linux 的 Windows 子系统）'
        distro      = 'WSL 2 上的 Linux 发行版'
        docker      = '已安装 Docker Desktop'
        running     = 'Docker Desktop 已启动'
        integrated  = '在 {0} 里能用 Docker'
        memory      = '给容器的内存：{0} GB（{2} 需要 {1} GB）'
        fixwindows  = '先更新 Windows：设置 > Windows 更新。WSL 2 需要 Windows 10 2004 版（内部版本 19041）或 Windows 11。'
        fixwsl      = "以管理员身份打开 PowerShell，运行：`n      wsl --install -d Ubuntu-24.04`n然后重启电脑，从开始菜单打开一次 Ubuntu，设好 Linux 用户名和密码。"
        fixdistro   = "在 WSL 2 上装 Ubuntu（以管理员身份打开 PowerShell）：`n      wsl --install -d Ubuntu-24.04`n已有的 WSL 1 发行版可以用这条命令升级：wsl --set-version <名称> 2"
        fixdocker   = "安装 Docker Desktop：https://www.docker.com/products/docker-desktop/`n安装时保留勾选「Use WSL 2 instead of Hyper-V」，按提示重启。"
        fixrunning  = '从开始菜单启动 Docker Desktop，等它显示 Engine running。'
        fixintegr   = '在 Docker Desktop 里：Settings > Resources > WSL integration > 打开 {0} > Apply & restart。'
        fixmemory   = "给 WSL 多分一些内存：新建文件 %UserProfile%\.wslconfig，内容`n      [wsl2]`n      memory={0}GB`n然后运行 wsl --shutdown，再启动 Docker Desktop。"
        allgood     = '装问渠需要的都齐了。'
        fixfirst    = '把标「缺」的几项按上面的步骤补上，再运行一次本脚本。这台电脑上什么都没有改。'
        nocompany   = '第一次安装要给企业清单：-Company C:\路径\company.yaml'
        copying     = '把安装文件复制进 {0}（~/wenquest-ops）……'
        running_sh  = '在 {0} 里运行 install.sh……'
        done        = '装好了。用浏览器打开 {0}。'
    }
}

function Test-WqReady([string]$L, [string]$WantDistro, [string]$Mods) {
    $t = $Text[$L]
    $rows = @()
    $fix = @()
    $w = Get-WqWindows
    $rows += , @(($t.windows -f $w.Build, $MinBuild), $w.Ok)
    if (-not $w.Ok) { $fix += $t.fixwindows }
    $wsl = Get-WqWsl
    $rows += , @($t.wsl, $wsl.Installed)
    $d = $null
    if (-not $wsl.Installed) { $fix += $t.fixwsl } else {
        $d = Select-WqDistro $wsl $WantDistro
        $rows += , @($t.distro + $(if ($d) { " ($($d.Name))" } else { '' }), [bool]$d)
        if (-not $d) { $fix += $t.fixdistro }
    }
    $dk = Get-WqDocker $(if ($d) { $d.Name } else { '' })
    $rows += , @($t.docker, $dk.Installed)
    if (-not $dk.Installed) { $fix += $t.fixdocker } else {
        $rows += , @($t.running, $dk.Running)
        if (-not $dk.Running) { $fix += $t.fixrunning }
    }
    if ($d -and $dk.Running) {
        $rows += , @(($t.integrated -f $d.Name), [bool]$dk.InLinux)
        if (-not $dk.InLinux) { $fix += ($t.fixintegr -f $d.Name) }
        $need = if ("$Mods" -match 'erp' -or -not $Mods) { 8 } else { 2 }
        $label = if ($need -eq 8) { 'ERP' } else { 'Quality' }
        if ($dk.MemoryGB -gt 0) {
            $rows += , @(($t.memory -f $dk.MemoryGB, $need, $label), ($dk.MemoryGB + 1 -ge $need))
            if ($dk.MemoryGB + 1 -lt $need) { $fix += ($t.fixmemory -f ($need + 2)) }
        }
    }
    return [pscustomobject]@{ Rows = $rows; Fix = $fix; Distro = $d; Ok = ($fix.Count -eq 0) }
}

function Show-WqReport($R, [string]$L) {
    $t = $Text[$L]
    Write-Output $t.title
    foreach ($row in $R.Rows) {
        $mark = if ($row[1]) { "  [$($t.ok)]" } else { "  [$($t.missing)]" }
        Write-Output ("{0,-8} {1}" -f $mark, $row[0])
    }
    Write-Output ''
    if ($R.Ok) { Write-Output $t.allgood; return }
    $i = 1
    foreach ($f in $R.Fix) { Write-Output ("{0}. {1}" -f $i, $f); $i++ }
    Write-Output ''
    Write-Output $t.fixfirst
}

function Get-WqInstallArgs([string]$CompanyInLinux, [string]$Mods, [string]$Dom, [string]$Mail, [string[]]$Extra) {
    $a = @()
    if ($Mods) { $a += @('--modules', ($Mods -replace '\s', '')) }
    if ($CompanyInLinux) { $a += @('--company', $CompanyInLinux) }
    $a += @('--domain', $Dom)
    if ($Mail) { $a += @('--email', $Mail) } else { $a += '--tls-internal' }
    return $a + @($Extra | Where-Object { $_ })
}

function Install-Wq($R, [string]$L) {
    $t = $Text[$L]
    $name = $R.Distro.Name
    $here = Invoke-WqExe 'wsl.exe' @('-d', $name, '--', 'wslpath', '-a', $PSScriptRoot)
    if ($here.Code -ne 0) { throw $here.Text }
    Write-Output ($t.copying -f $name)
    $copy = "mkdir -p ~/wenquest-ops && cp -r '$($here.Text.Trim())'/. ~/wenquest-ops/ && chmod +x ~/wenquest-ops/*.sh"
    $inLinux = ''
    if ($Company) {
        $c = Invoke-WqExe 'wsl.exe' @('-d', $name, '--', 'wslpath', '-a', (Resolve-Path $Company).Path)
        if ($c.Code -ne 0) { throw $c.Text }
        $copy += " && cp '$($c.Text.Trim())' ~/wenquest-ops/company.input.yaml"
        $inLinux = 'company.input.yaml'
    }
    $r = Invoke-WqExe 'wsl.exe' @('-d', $name, '--', 'bash', '-c', $copy)
    if ($r.Code -ne 0) { throw $r.Text }
    Write-Output ($t.running_sh -f $name)
    $quoted = (Get-WqInstallArgs $inLinux $Modules $Domain $Email $More | ForEach-Object { "'" + ($_ -replace "'", "'\''") + "'" }) -join ' '
    & wsl.exe -d $name -- bash -lc "cd ~/wenquest-ops && ./install.sh $quoted"   # in this window: it may ask questions
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output ($t.done -f "https://$Domain")
}

# dot-sourced by the tests: functions only
if ($MyInvocation.InvocationName -eq '.') { return }

$L = Get-WqLang $Lang
$R = Test-WqReady $L $Distro $Modules
Show-WqReport $R $L
if (-not $R.Ok) { exit 2 }
if ($CheckOnly) { exit 0 }
Install-Wq $R $L
