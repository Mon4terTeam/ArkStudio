param([string]$Python = 'python', [string]$MinHookDir, [string]$OutputDir)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$project = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
& $Python (Join-Path $PSScriptRoot 'gen_ark_dts.py')
if ($LASTEXITCODE -ne 0) { throw 'Failed to sync ark-engine.d.ts from ark_script_api.inl' }
$toolchainDir = Join-Path $project 'toolchain'
$quickJsDir = Join-Path $toolchainDir 'quickjs-ng'
if (-not $OutputDir) { $OutputDir = Join-Path $project 'dependencies\player' }
if (-not $MinHookDir) { $MinHookDir = Join-Path $toolchainDir 'minhook-1.3.4' }
$outputDirectory = [IO.Path]::GetFullPath($OutputDir)
$buildDirectory = Join-Path $outputDirectory 'build'
$minHook = [IO.Path]::GetFullPath($MinHookDir)
$reportPath = Join-Path $buildDirectory 'build.json'
$outputPath = Join-Path $outputDirectory 'ArkStudioPlayer.exe'

$report = [ordered]@{
    schema = 'arkstudio-native-build-v1'
    started_utc = [DateTime]::UtcNow.ToString('o')
    finished_utc = $null
    status = 'preparing'
    error = $null
    architecture = 'x64'
    toolchain = $null
    dependencies = @([ordered]@{
        name = 'MinHook'; version = '1.3.4'; source = 'https://github.com/TsudaKageyu/minhook/tree/v1.3.4'
        directory = $minHook; license = 'native/licenses/minhook.txt'
    })
    sources = @()
    commands = @()
    output = $null
}

function Get-FileHash([string]$LiteralPath, [string]$Algorithm = 'SHA256') {
    if ($Algorithm -ne 'SHA256') { throw 'Only SHA256 is supported' }
    $stream = [IO.File]::OpenRead($LiteralPath)
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { return [pscustomobject]@{Hash=([BitConverter]::ToString($hasher.ComputeHash($stream))).Replace('-', '')} }
    finally { $hasher.Dispose(); $stream.Dispose() }
}

function Get-SourceRecord([string]$path) {
    $file = Get-Item -LiteralPath $path
    if ($file.PSIsContainer) { throw "Expected a source file: $path" }
    [ordered]@{
        path = $file.FullName
        bytes = $file.Length
        sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}

function Quote-NativeArgument([string]$value) {
    $escaped = [regex]::Replace($value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

function Invoke-BuildCommand([string]$stage, [string]$executable, [string[]]$arguments) {
    $record = [ordered]@{
        stage = $stage; executable = $executable; arguments = @($arguments)
        exit_code = $null; elapsed_seconds = $null; stdout = ''; stderr = ''; error = $null
    }
    $report.commands += $record
    $process = [Diagnostics.Process]::new()
    $timer = [Diagnostics.Stopwatch]::StartNew()
    try {
        $process.StartInfo.FileName = $executable
        $process.StartInfo.Arguments = (@($arguments | ForEach-Object { Quote-NativeArgument $_ }) -join ' ')
        $process.StartInfo.WorkingDirectory = $project
        $process.StartInfo.UseShellExecute = $false
        $process.StartInfo.CreateNoWindow = $true
        $process.StartInfo.RedirectStandardOutput = $true
        $process.StartInfo.RedirectStandardError = $true
        $process.StartInfo.EnvironmentVariables['VSLANG'] = '1033'
        if ($stage -eq 'link_player') {
            $sdkBin = Join-Path $report.toolchain.sdk_root "bin\$($report.toolchain.sdk_version)\x64"
            $linkBin = Split-Path -Parent $report.toolchain.linker
            $process.StartInfo.EnvironmentVariables['PATH'] = $sdkBin + ';' + $linkBin + ';' + $process.StartInfo.EnvironmentVariables['PATH']
        }
        foreach ($name in @('CL', '_CL_', 'LINK', '_LINK_')) {
            $process.StartInfo.EnvironmentVariables.Remove($name)
        }
        if (-not $process.Start()) { throw "Could not start: $executable" }
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        $record.stdout = $stdout.GetAwaiter().GetResult()
        $record.stderr = $stderr.GetAwaiter().GetResult()
        $record.exit_code = $process.ExitCode
        if ($record.stdout) { Write-Host $record.stdout.TrimEnd() }
        if ($record.stderr) { Write-Host $record.stderr.TrimEnd() }
        if ($record.exit_code -ne 0) {
            throw "Build stage '$stage' failed with exit code $($record.exit_code)"
        }
        return $record.stdout
    } catch {
        $record.error = $_.Exception.Message
        throw
    } finally {
        $timer.Stop()
        $record.elapsed_seconds = [Math]::Round($timer.Elapsed.TotalSeconds, 3)
        $process.Dispose()
    }
}

function Find-VisualStudio {
    $programFiles = [Environment]::GetFolderPath([Environment+SpecialFolder]::ProgramFilesX86)
    $vswhere = Join-Path $programFiles 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
        $command = Get-Command vswhere.exe -ErrorAction SilentlyContinue
        if ($null -eq $command) { throw 'VS Installer vswhere.exe was not found; install MSVC x64 Build Tools first' }
        $vswhere = $command.Source
    }
    $installation = (Invoke-BuildCommand 'discover_visual_studio' $vswhere @(
        '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
        '-property', 'installationPath')).Trim()
    if (-not $installation -or -not (Test-Path -LiteralPath $installation -PathType Container)) {
        throw 'No installed Visual Studio instance provides the MSVC x64 toolchain'
    }
    $tools = Join-Path $installation 'VC\Tools\MSVC'
    $defaultFile = Join-Path $installation 'VC\Auxiliary\Build\Microsoft.VCToolsVersion.default.txt'
    $versions = @()
    if (Test-Path -LiteralPath $defaultFile -PathType Leaf) {
        $versions += (Get-Content -LiteralPath $defaultFile -Raw).Trim()
    }
    $versions += @(Get-ChildItem -LiteralPath $tools -Directory |
        Where-Object { $_.Name -match '^\d+\.\d+\.\d+$' } |
        Sort-Object { [Version]$_.Name } -Descending | Select-Object -ExpandProperty Name)
    foreach ($version in @($versions | Select-Object -Unique)) {
        $root = Join-Path $tools $version
        $compiler = Join-Path $root 'bin\Hostx64\x64\cl.exe'
        $linker = Join-Path $root 'bin\Hostx64\x64\link.exe'
        if ((Test-Path -LiteralPath $compiler -PathType Leaf) -and
            (Test-Path -LiteralPath $linker -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $root 'include\vector') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $root 'lib\x64\vcruntime.lib') -PathType Leaf)) {
            return [pscustomobject]@{ Installation = $installation; Root = $root; Version = $version; Compiler = $compiler; Linker = $linker }
        }
    }
    throw 'The installed MSVC x64 compiler, headers and libraries are incomplete'
}

function Find-WindowsSdk {
    $roots = @()
    foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64, [Microsoft.Win32.RegistryView]::Registry32)) {
        $registry = [Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::LocalMachine, $view)
        $key = $null
        try {
            $key = $registry.OpenSubKey('SOFTWARE\Microsoft\Windows Kits\Installed Roots')
            if ($null -ne $key) {
                $root = [string]$key.GetValue('KitsRoot10')
                if ($root) { $roots += $root }
            }
        } finally {
            if ($null -ne $key) { $key.Dispose() }
            $registry.Dispose()
        }
    }
    if ($env:WindowsSdkDir) { $roots += $env:WindowsSdkDir }
    foreach ($root in @($roots | Select-Object -Unique)) {
        $includeRoot = Join-Path $root 'Include'
        if (-not (Test-Path -LiteralPath $includeRoot -PathType Container)) { continue }
        $versions = @(Get-ChildItem -LiteralPath $includeRoot -Directory |
            Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' } |
            Sort-Object { [Version]$_.Name } -Descending)
        foreach ($version in $versions) {
            $name = $version.Name
            $required = @("Include\$name\um\Windows.h", "Include\$name\ucrt\stdio.h",
                "Include\$name\shared\sdkddkver.h", "Lib\$name\um\x64\kernel32.lib", "Lib\$name\ucrt\x64\ucrt.lib",
                "bin\$name\x64\mt.exe")
            if (@($required | Where-Object { -not (Test-Path -LiteralPath (Join-Path $root $_) -PathType Leaf) }).Count -eq 0) {
                return [pscustomobject]@{ Root = $root; Version = $name }
            }
        }
    }
    throw 'A complete Windows SDK with x64 headers and libraries was not found in the installed SDK registry'
}

try {
    $null = New-Item -ItemType Directory -Path $buildDirectory, $outputDirectory -Force
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'This Player build requires 64-bit Windows' }
    $msvc = Find-VisualStudio
    $sdk = Find-WindowsSdk
    $report.toolchain = [ordered]@{
        visual_studio = $msvc.Installation; msvc_version = $msvc.Version
        compiler = $msvc.Compiler; compiler_sha256 = (Get-FileHash -LiteralPath $msvc.Compiler -Algorithm SHA256).Hash.ToLowerInvariant()
        linker = $msvc.Linker; linker_sha256 = (Get-FileHash -LiteralPath $msvc.Linker -Algorithm SHA256).Hash.ToLowerInvariant()
        sdk_root = $sdk.Root; sdk_version = $sdk.Version
    }
    $sourcesManifestPath = Join-Path $PSScriptRoot 'sources.json'
    $sourcesManifest = Get-Content -LiteralPath $sourcesManifestPath -Raw | ConvertFrom-Json
    $projectSources = @($sourcesManifest.cpp_sources)
    $minHookSources = @($sourcesManifest.minhook_sources | ForEach-Object { $_ -replace '/', '\' })
    $quickJsSources = @($sourcesManifest.quickjs_sources)
    $files = @($projectSources | ForEach-Object { Join-Path $PSScriptRoot $_ })
    $files += @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.h' -File -Recurse | Select-Object -ExpandProperty FullName)
    $files += @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.inl' -File | Select-Object -ExpandProperty FullName)
    $files += @($minHookSources | ForEach-Object { Join-Path $minHook $_ })
    $files += @(Get-ChildItem -LiteralPath (Join-Path $minHook 'src') -Filter '*.h' -File -Recurse | Select-Object -ExpandProperty FullName)
    $files += @(Join-Path $minHook 'include\MinHook.h'; Join-Path $minHook 'LICENSE.txt'; Join-Path $PSScriptRoot 'licenses\minhook.txt'; Join-Path $PSScriptRoot 'ArkStudioPlayer.manifest'; $sourcesManifestPath; $PSCommandPath)
    $report.sources = @($files | Select-Object -Unique | ForEach-Object { Get-SourceRecord $_ })
    if ((Get-FileHash -LiteralPath (Join-Path $minHook 'LICENSE.txt') -Algorithm SHA256).Hash -ne
        (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot 'licenses\minhook.txt') -Algorithm SHA256).Hash) {
        throw 'The tracked MinHook license differs from its complete upstream LICENSE.txt'
    }
    $includes = @(
        '/I' + (Join-Path $msvc.Root 'include')
        '/I' + (Join-Path $sdk.Root "Include\$($sdk.Version)\ucrt")
        '/I' + (Join-Path $sdk.Root "Include\$($sdk.Version)\um")
        '/I' + (Join-Path $sdk.Root "Include\$($sdk.Version)\shared")
        '/I' + (Join-Path $minHook 'include')
        '/I' + $toolchainDir
        '/I' + $quickJsDir
        '/I' + $PSScriptRoot
    )
    $objects = @()
    $report.status = 'compiling'
    foreach ($source in $projectSources) {
        $object = Join-Path $buildDirectory ('ark_' + [IO.Path]::GetFileNameWithoutExtension($source) + '.obj')
        $arguments = @('/nologo', '/utf-8', '/std:c++20', '/W4', '/WX', '/O2', '/EHsc', '/MD', '/c') + $includes +
            @(('/Fo' + $object), (Join-Path $PSScriptRoot $source))
        $null = Invoke-BuildCommand ('compile_project_' + $source) $msvc.Compiler $arguments
        $objects += $object
    }
    foreach ($source in $minHookSources) {
        $object = Join-Path $buildDirectory ('minhook_' + [IO.Path]::GetFileNameWithoutExtension($source) + '.obj')
        $arguments = @('/nologo', '/utf-8', '/TC', '/W3', '/WX-', '/O2', '/MD', '/c') + $includes +
            @(('/Fo' + $object), (Join-Path $minHook $source))
        $null = Invoke-BuildCommand ('compile_minhook_' + $source) $msvc.Compiler $arguments
        $objects += $object
    }
    foreach ($source in $quickJsSources) {
        $object = Join-Path $buildDirectory ('qjs_' + [IO.Path]::GetFileNameWithoutExtension($source) + '.obj')
        $arguments = @('/nologo', '/utf-8', '/TC', '/std:c11', '/experimental:c11atomics', '/W1', '/WX-', '/O2', '/MD', '/DWIN32_LEAN_AND_MEAN', '/D_WIN32_WINNT=0x0601', '/D_CRT_SECURE_NO_WARNINGS', '/c') + $includes +
            @(('/Fo' + $object), (Join-Path $quickJsDir $source))
        $null = Invoke-BuildCommand ('compile_quickjs_' + $source) $msvc.Compiler $arguments
        $objects += $object
    }
    $report.status = 'linking'
    $arguments = @('/NOLOGO', '/MACHINE:X64', '/SUBSYSTEM:WINDOWS', '/STACK:8388608', '/INCREMENTAL:NO', '/DYNAMICBASE', '/NXCOMPAT', '/MANIFEST:EMBED', ('/MANIFESTINPUT:' + (Join-Path $PSScriptRoot 'ArkStudioPlayer.manifest')), ('/OUT:' + $outputPath),
        ('/LIBPATH:' + (Join-Path $msvc.Root 'lib\x64')),
        ('/LIBPATH:' + (Join-Path $sdk.Root "Lib\$($sdk.Version)\ucrt\x64")),
        ('/LIBPATH:' + (Join-Path $sdk.Root "Lib\$($sdk.Version)\um\x64"))) +
        $objects + @('kernel32.lib', 'user32.lib', 'bcrypt.lib', 'shell32.lib', 'advapi32.lib', 'ws2_32.lib')
    $null = Invoke-BuildCommand 'link_player' $msvc.Linker $arguments
    $report.output = Get-SourceRecord $outputPath
    $report.status = 'succeeded'
} catch {
    $report.status = 'failed'
    $report.error = $_.Exception.Message
    throw
} finally {
    $report.finished_utc = [DateTime]::UtcNow.ToString('o')
    if (Test-Path -LiteralPath $buildDirectory -PathType Container) {
        [IO.File]::WriteAllText($reportPath, ($report | ConvertTo-Json -Depth 10), [Text.UTF8Encoding]::new($false))
    }
}
Write-Host "Built $outputPath"
Write-Host "Build record: $reportPath"
