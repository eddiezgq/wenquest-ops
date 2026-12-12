# Pester 5 tests for deploy/install.ps1 (ADR-0034 34b, issue #146). Run on the GitHub Windows runner (ci.yml,
# install-windows): wsl.exe, docker.exe and the Windows version are stood in for, so every branch of the check and
# its English and Chinese steps are covered without changing the machine.

BeforeAll {
    . (Join-Path $PSScriptRoot '..\..\deploy\install.ps1')

    $script:Wsl = $null      # what wsl.exe --list --verbose answers; $null = WSL not installed
    $script:DockerUp = $true
    $script:DockerInstalled = $true
    $script:InLinux = $true
    $script:MemGB = 16
    $script:Build = 22631

    Mock Get-WqWindows { [pscustomobject]@{ Build = $script:Build; Ok = ($script:Build -ge 19041) } }
    Mock Test-Path { $script:DockerInstalled } -ParameterFilter { "$Path" -like '*Docker Desktop.exe' }
    Mock Invoke-WqExe {
        $a = $ArgList -join ' '
        switch -Regex ("$Exe $a") {
            '^wsl\.exe --list --verbose' {
                if ($null -eq $script:Wsl) { return [pscustomobject]@{ Code = 1; Text = 'not installed' } }
                return [pscustomobject]@{ Code = 0; Text = $script:Wsl }
            }
            '^wsl\.exe -d \S+ -- docker compose version' {
                return [pscustomobject]@{ Code = $(if ($script:InLinux) { 0 } else { 1 }); Text = '' }
            }
            '^docker\.exe version' {
                return [pscustomobject]@{ Code = $(if ($script:DockerUp) { 0 } else { 1 }); Text = '27.3.1' }
            }
            '^docker\.exe info' {
                return [pscustomobject]@{ Code = 0; Text = "$([int64]$script:MemGB * 1GB)" }
            }
            default { return [pscustomobject]@{ Code = 1; Text = "unexpected: $Exe $a" } }
        }
    }
    $script:Good = "  NAME              STATE           VERSION`n* Ubuntu-24.04      Running         2`n  docker-desktop    Running         2"
}

Describe 'reading WSL' {
    It 'lists WSL 2 distributions and leaves out Docker Desktop''s own' {
        $script:Wsl = "  NAME            STATE    VERSION`n* Debian          Stopped  1`n  Ubuntu-24.04    Running  2`n  docker-desktop  Running  2"
        $w = Get-WqWsl
        $w.Installed | Should -BeTrue
        ($w.Distros | ForEach-Object Name) | Should -Be @('Debian', 'Ubuntu-24.04')
        (Select-WqDistro $w '').Name | Should -Be 'Ubuntu-24.04'          # the default is on WSL 1: the WSL 2 one
        Select-WqDistro $w 'Debian' | Should -BeNullOrEmpty
    }
}

Describe 'the check, step by step' {
    BeforeEach {
        $script:Wsl = $script:Good; $script:DockerUp = $true; $script:DockerInstalled = $true
        $script:InLinux = $true; $script:MemGB = 16; $script:Build = 22631
    }

    It 'is ready when everything is there' {
        $r = Test-WqReady 'en' '' 'quality,erp'
        $r.Ok | Should -BeTrue
        $r.Distro.Name | Should -Be 'Ubuntu-24.04'
        (Show-WqReport $r 'en') -join "`n" | Should -Match 'Everything WenQuest Ops needs is here'
    }
    It 'says to update an old Windows' {
        $script:Build = 18363
        $r = Test-WqReady 'en' '' 'quality'
        $r.Ok | Should -BeFalse
        $r.Fix[0] | Should -Match 'Windows Update'
    }
    It 'says how to install WSL, in English and Chinese' {
        $script:Wsl = $null
        $en = (Show-WqReport (Test-WqReady 'en' '' 'quality') 'en') -join "`n"
        $en | Should -Match '\[MISSING\]\s+WSL'
        $en | Should -Match 'wsl --install -d Ubuntu-24.04'
        $en | Should -Match 'Nothing was changed on this computer'
        $zh = (Show-WqReport (Test-WqReady 'zh' '' 'quality') 'zh') -join "`n"
        $zh | Should -Match '以管理员身份打开 PowerShell'
        $zh | Should -Match '\[缺\]'
    }
    It 'says how to get a WSL 2 distribution' {
        $script:Wsl = "  NAME    STATE    VERSION`n* Debian  Stopped  1"
        (Test-WqReady 'en' '' 'quality').Fix -join ' ' | Should -Match 'wsl --set-version'
    }
    It 'says to install Docker Desktop' {
        $script:DockerInstalled = $false; $script:DockerUp = $false
        (Test-WqReady 'en' '' 'quality').Fix -join ' ' | Should -Match 'docker-desktop'
    }
    It 'says to start Docker Desktop' {
        $script:DockerUp = $false
        (Test-WqReady 'zh' '' 'quality').Fix -join ' ' | Should -Match '启动 Docker Desktop'
    }
    It 'says to turn on WSL integration for the distribution' {
        $script:InLinux = $false
        (Test-WqReady 'en' '' 'quality').Fix -join ' ' | Should -Match 'WSL integration > turn on Ubuntu-24.04'
    }
    It 'asks for more memory for ERP, not for quality alone' {
        $script:MemGB = 4
        (Test-WqReady 'en' '' 'quality').Ok | Should -BeTrue
        $r = Test-WqReady 'en' '' 'quality,erp'
        $r.Ok | Should -BeFalse
        $r.Fix -join ' ' | Should -Match 'memory=10GB'
        (Test-WqReady 'en' '' '').Ok | Should -BeFalse                     # no choice yet: may be ERP
    }
    It 'uses the distribution asked for' {
        (Test-WqReady 'en' 'Nope' 'quality').Fix -join ' ' | Should -Match 'Install Ubuntu on WSL 2'
    }
}

Describe 'install.sh options' {
    It 'one PC: Caddy''s own certificate' {
        $script:Modules = 'quality, erp'; $script:Domain = 'localhost'; $script:Email = ''; $script:More = @()
        Get-WqInstallArgs 'company.input.yaml' | Should -Be @('--modules', 'quality,erp', '--company',
            'company.input.yaml', '--domain', 'localhost', '--tls-internal')
    }
    It 'a real domain: Let''s Encrypt' {
        $script:Modules = ''; $script:Domain = 'ops.example.com'; $script:Email = 'it@example.com'
        $script:More = @('--registry-token', 'abc')
        Get-WqInstallArgs '' | Should -Be @('--domain', 'ops.example.com', '--email', 'it@example.com',
            '--registry-token', 'abc')
    }
}
