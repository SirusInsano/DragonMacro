$ErrorActionPreference = "Stop"

# Build unico: Gradle + AGP (necessario para mesclar AARs do ML Kit OCR, .so e assets).
$ProjectDir = "F:\Antigravity IDE\DragonMacro\android-apk"
$DistDir    = "F:\Antigravity IDE\DragonMacro\dist"
$TempDir    = "F:\Temp\DragonMacroApkBuild"
New-Item -ItemType Directory -Force -Path $DistDir, $TempDir | Out-Null
$env:TEMP = $TempDir
$env:TMP  = $TempDir
$env:ANDROID_USER_HOME = "F:\Android\.android"
$env:GRADLE_USER_HOME  = "F:\Android\GradleUserHome"
$env:ANDROID_HOME      = "F:\Android\Sdk"
$env:ANDROID_SDK_ROOT  = "F:\Android\Sdk"

$JavaHome = "C:\Program Files\Eclipse Adoptium\jdk-17.0.21.9-hotspot"
if (-not (Test-Path "$JavaHome\bin\java.exe")) {
    $JavaHome = "F:\Android\Android Studio\jbr"
}
$env:JAVA_HOME = $JavaHome

$Gradle = "F:\Android\GradleUserHome\wrapper\dists\gradle-9.6.0-bin\42k10rwplmzkhuboz9kdazi7s\gradle-9.6.0\bin\gradle.bat"
if (-not (Test-Path $Gradle)) {
    $Gradle = (Get-ChildItem "F:\Android\GradleUserHome\wrapper\dists" -Recurse -Filter gradle.bat | Select-Object -First 1).FullName
}
if (-not $Gradle) { throw "Gradle nao encontrado" }

Write-Host "[1/3] Compilando APK release (Gradle + ML Kit OCR)..."
Push-Location $ProjectDir
try {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $Gradle assembleRelease --no-daemon 2>&1 | ForEach-Object { Write-Host $_ }
    $gradleExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($gradleExit -ne 0) { throw "Falha no gradle assembleRelease (exit $gradleExit)" }
} finally {
    Pop-Location
}

$BuiltApk = Join-Path $ProjectDir "build\outputs\apk\release\DragonMacro-release.apk"
if (-not (Test-Path $BuiltApk)) { throw "APK release nao gerado: $BuiltApk" }

Write-Host "[2/3] Copiando para dist e raiz do projeto..."
$FinalApkDist = Join-Path $DistDir "DragonMacro.apk"
$FinalApkProj = Join-Path $ProjectDir "DragonMacro.apk"
Copy-Item -Force $BuiltApk $FinalApkDist
Copy-Item -Force $BuiltApk $FinalApkProj

Write-Host "[3/3] Verificando assinatura..."
$BuildTools = "F:\Android\Sdk\build-tools\36.0.0"
$ApkSigner = Join-Path $BuildTools "apksigner.bat"
$prevEap2 = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $ApkSigner verify --verbose $FinalApkDist 2>&1 | ForEach-Object { Write-Host $_ }
$verifyExit = $LASTEXITCODE
$ErrorActionPreference = $prevEap2
if ($verifyExit -ne 0) { throw "Falha na verificacao da assinatura" }

$ApkInfo = Get-Item $FinalApkDist
Write-Host "SUCESSO! APK gerado e assinado:"
Write-Host " -> $($ApkInfo.FullName) ($($ApkInfo.Length) bytes)"
Write-Host " -> $FinalApkProj"
