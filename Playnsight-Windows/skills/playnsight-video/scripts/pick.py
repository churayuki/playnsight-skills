"""Select one movie on this computer. Never persist the last selection or copy the source."""
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

import footage

PANEL = """use scripting additions
on run
    try
        set chosenMovie to choose file with prompt "Playnsight｜試合動画を1本選んでください" of type {"public.movie", "public.video", "mp4", "mov", "m4v", "mkv", "avi", "mts", "m2ts", "webm"} without multiple selections allowed
        return POSIX path of chosenMovie
    on error number -128
        return ""
    end try
end run
"""


WIN_PANEL = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
if (![Environment]::UserInteractive) { throw 'A local desktop is required.' }
$picker = New-Object System.Windows.Forms.OpenFileDialog
try {
    $picker.Title = 'Playnsight | 試合動画を1本選んでください'
    $picker.Multiselect = $false
    $picker.CheckFileExists = $true
    $picker.RestoreDirectory = $true
    $picker.Filter = '動画|*.mp4;*.mov;*.m4v;*.mkv;*.avi;*.mts;*.m2ts;*.webm'
    if ($picker.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
        [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        [Console]::Write($picker.FileName)
    }
} finally { $picker.Dispose() }
"""


def choose():
    try:
        if os.name == 'nt':
            ps = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            args = [ps, '-NoProfile', '-STA', '-Command', WIN_PANEL]
        else:
            args = ['/usr/bin/osascript', '-e', PANEL]
        result = subprocess.run(args, capture_output=True, timeout=600, check=True)
    except subprocess.TimeoutExpired:
        raise SystemExit('選択時間が過ぎました。必要なときにもう一度「試合動画を選んで解析して」と送ってください。')
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit('選択画面を開けません。パソコンのローカルプロジェクトと画面表示の許可を確認してください。')
    # osascript adds one newline. Spaces and line breaks in the name are data.
    path = (result.stdout.decode('utf-8-sig') if os.name == 'nt' else
            os.fsdecode(result.stdout.removesuffix(b'\n')))
    if not path:
        print('動画の選択をキャンセルしました。解析は始めていません。')
        raise SystemExit(3)
    src = Path(path)
    try:
        if not src.is_absolute() or not src.is_file():
            raise OSError()
        with src.open('rb') as handle:
            if not handle.read(1):
                raise SystemExit('空のファイルです。再生できる動画を選んでください。')
        return src.resolve(strict=True)
    except OSError:
        raise SystemExit('動画を読み取れません。パソコンに保存済みか、外付けドライブの接続と読み取り許可を確認してください。')


def start(project, options):
    dest = project/'解析結果'
    if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
        raise SystemExit('「解析結果」の保存先を確認してください。')
    video = choose()
    tag = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3)
    run = dest/tag
    try:
        args = footage.parse_args([str(run), 'init', str(video), *options])
        footage.init(run, args, show_path=False)
    except OSError:
        raise SystemExit('事前検査を中止しました。保存先の空き容量とドライブの接続、読み取り許可を確認してください。') from None
    except (ValueError, StopIteration, KeyError, subprocess.CalledProcessError):
        raise SystemExit('事前検査を中止しました。動画の形式・黒塗り範囲・空き容量を確認し、再度選んでください。') from None
    print(json.dumps({'run': str(run.relative_to(project)), 'filename': video.name}, ensure_ascii=False))


if __name__ == '__main__':
    start(Path.cwd(), sys.argv[1:])
