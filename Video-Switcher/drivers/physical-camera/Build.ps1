param(
    [Parameter(Mandatory)][string]$WdkPackage,
    [Parameter(Mandatory)][string]$Msvc,
    [Parameter(Mandatory)][string]$Sdk,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
$wdk = Join-Path $WdkPackage 'Include/10.0.26100.0/km'
$lib = Join-Path $WdkPackage 'Lib/10.0.26100.0/km/x64'
$bin = Join-Path $Msvc 'bin/Hostx64/x64'
$intermediate = Join-Path $Output 'obj'
$package = Join-Path $Output 'package'
New-Item -ItemType Directory -Force -Path $intermediate,$package | Out-Null
$obj = Join-Path $intermediate 'CameraFilter.obj'
$sys = Join-Path $package 'CameraFilter.sys'

& (Join-Path $bin 'cl.exe') /nologo /c /W4 /WX /kernel /GS /Gz /Zl /O2 /D_AMD64_ /DAMD64 /D_WIN64 /DNTDDI_VERSION=0x0A000008 /D_WIN32_WINNT=0x0A00 "/I$wdk" "/I$Sdk/shared" "/I$Sdk/um" "/I$Sdk/ucrt" "/I$Msvc/include" "/Fo$obj" (Join-Path $PSScriptRoot 'CameraFilter.c')
if ($LASTEXITCODE) { throw 'Driver compilation failed.' }

& (Join-Path $bin 'link.exe') /nologo /WX /driver /kernel /subsystem:native,10.00 /machine:x64 /entry:GsDriverEntry /nodefaultlib /integritycheck "/out:$sys" $obj (Join-Path $lib 'ntoskrnl.lib') (Join-Path $lib 'BufferOverflowFastFailK.lib') (Join-Path $lib 'wdmsec.lib')
if ($LASTEXITCODE) { throw 'Driver linking failed.' }

Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'CameraFilter.inf') -Destination $package
& (Join-Path $WdkPackage 'bin/10.0.26100.0/x86/Inf2Cat.exe') "/driver:$package" /os:10_VB_X64 /uselocaltime
if ($LASTEXITCODE) { throw 'Driver catalog validation failed.' }
