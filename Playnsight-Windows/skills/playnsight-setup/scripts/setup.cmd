@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PATH=%SystemRoot%\System32;%SystemRoot%\System32\WindowsPowerShell\v1.0;%SystemRoot%"
set "PSModulePath=%SystemRoot%\System32\WindowsPowerShell\v1.0\Modules"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "NODE_OPTIONS="
set "NODE_PATH="
set "VIRTUAL_ENV="
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "NoDefaultCurrentDirectoryInExePath=1"
if /i not "%PROCESSOR_ARCHITECTURE%"=="AMD64" goto unsupported
if defined CODEX_CLOUD goto unsupported
if defined CODESPACES goto unsupported
if defined SSH_CONNECTION goto unsupported
if defined SSH_CLIENT goto unsupported
if defined SSH_TTY goto unsupported
if /i "%SESSIONNAME:~0,3%"=="RDP" goto unsupported
if not exist "START.html" goto unsupported
if not exist "AGENTS.md" goto unsupported
if /i not "%~dp0"=="%CD%\skills\playnsight-setup\scripts\" goto unsupported
set "ROOT=%CD%\skills\.playnsight"
set "SPEC=%~dp0windows-x64.lock"
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "KEY="
for /f %%i in ('powershell.exe -NoProfile -NonInteractive -Command "[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($env:SPEC))).Replace('-','').Substring(0,16)"') do set "KEY=%%i"
if not defined KEY exit /b 1
set "DEST=%ROOT%\win-%KEY%"
"%PS%" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; foreach ($p in @($env:ROOT,$env:DEST)) { if ((Test-Path -LiteralPath $p) -and ((Get-Item -Force -LiteralPath $p).Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Use a fresh local folder.'} }"
if errorlevel 1 exit /b 1
if exist "%DEST%\ready" goto use
if exist "%DEST%" goto failed
if not "%~1"=="install" exit /b 2
set "STAGE=%ROOT%\tmp-%RANDOM%-%RANDOM%"
mkdir "%STAGE%" || goto failed
echo 1/3 Downloading Python for this project ...
"%PS%" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($env:STAGE)).AvailableFreeSpace -lt 2GB) {throw '2 GB free space required'}; $row=[IO.File]::ReadAllLines($env:SPEC)[0].Split(' '); if (!$row[2].StartsWith('https://github.com/astral-sh/python-build-standalone/releases/download/')) {throw 'Invalid source'}; $pkg=[IO.Path]::Combine($env:STAGE,'python.tar.gz'); & ($env:SystemRoot+'\System32\curl.exe') -q -fsSL --proto '=https' --proto-redir '=https' --retry 2 --max-time 420 -o $pkg $row[2]; if ($LASTEXITCODE -ne 0 -or [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($pkg))).Replace('-','') -ne $row[1]) {throw 'Python download failed checksum verification'}"
if errorlevel 1 goto failed
rem Supply a relative archive path: inbox tar can lose Unicode in its arguments.
pushd "%STAGE%" || goto failed
"%SystemRoot%\System32\tar.exe" -xf python.tar.gz
set "TAR_EXIT=%errorlevel%"
popd
if not "%TAR_EXIT%"=="0" goto failed
"%STAGE%\python\python.exe" -I -B -X utf8 "%~dp0windows_setup.py" install || goto failed
"%PS%" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; for ($tryNo=0; ; $tryNo++) { try { [IO.Directory]::Move($env:STAGE,$env:DEST); break } catch [IO.IOException],[UnauthorizedAccessException] { if ($tryNo -ge 8 -or [IO.Directory]::Exists($env:DEST)) { throw }; [Threading.Thread]::Sleep(250 * ($tryNo + 1)) } }" || goto failed
:use
"%DEST%\python\python.exe" -I -B -X utf8 "%~dp0windows_setup.py" %*
exit /b %errorlevel%
:unsupported
echo Open Playnsight-Windows as a local Windows x64 project. Do not upload the video.
exit /b 4
:failed
echo Setup could not finish. Check the error above. No existing installation was replaced.
exit /b 1
