$projectRoot = "D:\Projetos\auto_accept"
$srcDir = Join-Path $projectRoot 'src'
$binDir = Join-Path $srcDir 'bin'
$distDir = Join-Path $projectRoot 'dist'
$mainPy = Join-Path $srcDir 'main.py'

$binFiles = Get-ChildItem -Path $binDir -File | ForEach-Object { "--add-data=$($binDir)\$($_.Name);bin" }
$configFile = Join-Path $projectRoot 'config.json'
$datas = $binFiles + @("--add-data=$configFile;.")

$excludes = @(
  "--exclude-module=torch",
  "--exclude-module=torchvision",
  "--exclude-module=torchaudio",
  "--exclude-module=matplotlib",
  "--exclude-module=pandas",
  "--exclude-module=scipy",
  "--exclude-module=skimage"
)

# Note: skimage is needed by app; cannot exclude. Remove skimage from excludes.
$excludes = $excludes | Where-Object { $_ -ne "--exclude-module=skimage" -and $_ -ne "--exclude-module=scipy" }

$args = @('--onefile','--noconsole','--name=auto_accept',"--icon=$binDir\icon.ico",'--hidden-import=sounddevice') + $datas + $excludes + @($mainPy)

if (Test-Path $distDir) { Remove-Item $distDir -Recurse -Force }
Push-Location $projectRoot
pyinstaller @args
Pop-Location

$exePath = Join-Path $distDir 'auto_accept.exe'
if (Test-Path $exePath) {
  Write-Host "Built: $exePath"
  Start-Process $exePath
} else {
  Write-Host "Build failed: exe not found"
}