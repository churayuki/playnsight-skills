"""Per-project Windows runtime. Invoked by setup.cmd with the pinned interpreter."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
LOCK = HERE/'windows-x64.lock'
RUNTIME = Path(sys.executable).resolve().parent.parent
BIN = RUNTIME/'bin'
SOURCES = {
    'node.zip': 'https://nodejs.org/dist/',
    'ffmpeg.zip': 'https://github.com/GyanD/codexffmpeg/releases/download/',
}


def install():
    print('2/3　必要なソフトを取得して確認しています。', flush=True)
    wheels = []
    for line in LOCK.read_text('ascii').splitlines()[1:]:
        name, digest, url = line.split()
        if name in SOURCES:
            prefix = SOURCES[name]
        elif re.fullmatch(r'(numpy|pillow|qrcode)-[a-zA-Z0-9_.-]+[.]whl', name):
            prefix = 'https://files.pythonhosted.org/packages/'
            wheels.append(RUNTIME/name)
        else:
            raise ValueError('不明な配布物です。')
        if not url.startswith(prefix):
            raise ValueError('配布元が一致しません。')
        dest = RUNTIME/name
        print(name, flush=True)
        subprocess.run([Path(os.environ['SystemRoot'])/'System32/curl.exe', '-q', '-fsSL',
                        '--proto', '=https', '--proto-redir', '=https', '--retry', '2',
                        '--max-time', '420', '-o', dest, url], check=True)
        with dest.open('rb') as file:
            if hashlib.file_digest(file, 'sha256').hexdigest() != digest:
                raise ValueError('取得したファイルが一致しません。')
    BIN.mkdir()
    for name, items in [('node.zip', {'node.exe': 'node.exe', 'LICENSE': 'Node-LICENSE'}),
                        ('ffmpeg.zip', {'bin/ffmpeg.exe':'ffmpeg.exe', 'bin/ffprobe.exe':'ffprobe.exe',
                                        'LICENSE':'FFmpeg-LICENSE', 'README.txt':'FFmpeg-README.txt'})]:
        with ZipFile(RUNTIME/name) as z:
            for src, target in items.items():
                member, = [n for n in z.namelist() if n.partition('/')[2] == src]
                with z.open(member) as f, (BIN/target).open('xb') as out:
                    shutil.copyfileobj(f, out)
    subprocess.run([sys.executable, '-I', '-B', '-m', 'pip', '--isolated', '--disable-pip-version-check',
                    'install', '--quiet', '--no-cache-dir', '--no-compile', '--no-index', '--no-deps',
                    '--target', RUNTIME/'python/Lib/site-packages', *wheels], check=True)
    for p in [*wheels, RUNTIME/'python.tar.gz', RUNTIME/'node.zip', RUNTIME/'ffmpeg.zip']:
        p.unlink()


def main(args):
    action = args[0] if args else 'check'
    ready = RUNTIME/'ready'
    key = hashlib.sha256(LOCK.read_bytes()).hexdigest()
    base = SKILLS/'.playnsight'
    if (RUNTIME.parent != base or Path.cwd().resolve() != SKILLS.parent or
            any(p.is_junction() or p.is_symlink() for p in (base, RUNTIME, BIN))):
        raise ValueError('展開したローカルプロジェクトを開き直してください。')
    fresh = action == 'install' and not ready.exists()
    if fresh:
        if not RUNTIME.name.startswith('tmp-'):
            raise ValueError('新しいフォルダで準備してください。')
        install()
    elif not ready.is_file() or ready.read_text('ascii') != key:
        raise ValueError('専用環境が一致しません。別の場所に展開してください。')
    tools = {name: BIN/(name+'.exe') for name in ('node','ffmpeg','ffprobe')}
    if not all(p.is_file() for p in tools.values()):
        raise ValueError('専用環境の一部が見つかりません。')
    os.environ['PATH'] = str(BIN)+os.pathsep+os.environ['PATH']
    os.environ['PY'] = sys.executable
    if action in ('check', 'install'):
        print('3/3　テスト映像で動作を確認します。', flush=True)
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', HERE/'check.py', RUNTIME], check=True)
        if fresh:
            ready.write_text(key, 'ascii')
        else:
            print('準備ができています。')
        return 0
    if action == 'choose':
        args = ['run', 'python3', str(SKILLS/'playnsight-video/scripts/pick.py'), *args[1:]]
    if args[0] != 'run' or len(args) < 2:
        raise ValueError('check / install / choose / run を指定してください。')
    if args[1] in ('python', 'python3', sys.executable):
        command = [sys.executable, '-B', '-s', '-X', 'utf8']
    elif args[1] in tools:
        command = [tools[args[1]]]
    else:
        raise ValueError('専用の Python、Node.js、FFmpeg、ffprobe を指定してください。')
    return subprocess.call([*command, *args[2:]])


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        sys.exit(f'準備または実行を中止しました。{e}')
