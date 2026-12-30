#!/bin/bash
# macOS includes /bin/bash 3.2. Keep this path independent of Homebrew and Xcode.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset PYTHONHOME PYTHONPATH NODE_OPTIONS NODE_PATH VIRTUAL_ENV
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
here=$(cd -P "$(dirname "$0")" && pwd)
skills=$(cd -P "$here/../.." && pwd)
fail() { echo "$1" >&2; exit 1; }
action=${1:-check}
case "$action" in check|install|run|choose) ;; *) fail "初期設定または動作確認を指定してください。" ;; esac
local_only() {
    echo "MacでCodexのローカルプロジェクトを開き、START.html のある Playnsight-Mac フォルダでやり直してください。動画の添付は不要です。" >&2
    exit 4
}
[[ $(uname -s) == Darwin ]] || local_only
project=$(cd -P "$skills/.." && pwd)
if [[ "$action" == choose || -f "$project/START.html" ]]; then
    [[ -f "$project/START.html" && -f "$project/AGENTS.md" && "$(pwd -P)" == "$project" ]] || local_only
    [[ -z "${SSH_CONNECTION:-}${SSH_CLIENT:-}${SSH_TTY:-}${CODEX_CLOUD:-}${CODESPACES:-}" ]] || local_only
    [[ $(/usr/bin/stat -f %u /dev/console 2>/dev/null) == "$UID" &&
       $(/bin/launchctl managername 2>/dev/null) == Aqua ]] || local_only
fi
arch=$(uname -m)
if [[ $(sysctl -n hw.optional.arm64 2>/dev/null || true) == 1 ]]; then arch=arm64; fi
case "$arch" in arm64|x86_64) ;; *) fail "このMacの種類にはまだ対応していません。" ;; esac
os=$(sw_vers -productVersion)
[[ ${os%%.*} -ge 13 ]] || fail "この版にはmacOS 13以降が必要です。"
for item in playnsight-{video,edit,import,setup}/SKILL.md playnsight-video/scripts/{footage,match,pick}.py playnsight-edit/scripts/{timeline,export,scoreboard}.py playnsight-edit/assets/logo_appbar.png playnsight-import/scripts/{prepare.py,rules.json,replay.js}; do
    [[ -f "$skills/$item" ]] || fail "必要なファイルがありません。ZIPを新しい場所に展開し直してください。"
done
lock="$here/$arch.lock"
checksum() { shasum -a 256 < "$1" | awk '{print $1}'; }
key=$(checksum "$lock")
base="$skills/.playnsight"
dest="$base/mac-$arch-${key:0:16}"
[[ ! -L "$base" && ! -L "$dest" ]] || fail "専用の保存先がリンクです。新しい場所でお試しください。"
activate() {
    export PATH="$1/bin:$1/python/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    export PY="$1/python/bin/python3"
    for exe in "$PY" "$1/bin/node" "$1/bin/ffmpeg" "$1/bin/ffprobe"; do
        [[ -x "$exe" ]] || fail "専用環境の一部が見つかりません。新しいフォルダで準備し直してください。"
    done
}
probe() {
    activate "$1"
    "$PY" -I -B "$here/check.py" "$1" || fail "動作確認に失敗しました。上の項目とエラーをCodexで確認してください。"
}
if [[ -e "$dest" ]]; then
    [[ -f "$dest/ready" && $(cat "$dest/ready") == "$key" ]] || fail "専用環境を確認できません。元のフォルダを残して新しい場所で準備してください。"
    if [[ "$action" == choose ]]; then
        shift
        activate "$dest"
        exec "$PY" -B "$skills/playnsight-video/scripts/pick.py" "$@"
    fi
    if [[ "$action" == run ]]; then
        shift
        [[ $# -gt 0 ]] || fail "実行する処理を指定してください。"
        activate "$dest"
        exec "$@"
    fi
    probe "$dest"
    echo "準備ができています。再ダウンロードは不要です。"
    exit 0
fi
if [[ "$action" != install ]]; then echo "初期設定はまだです。動画解析の準備を依頼してください。"; exit 2; fi
[[ "$skills" != *:* ]] || fail "フォルダ名にコロンが含まれています。別の場所でお試しください。"
free=$(df -Pk "$skills" | awk 'END {print $4}')
[[ $free -ge 1048576 ]] || fail "空き容量が不足しています。準備用に1GB以上空けてお試しください。"
mkdir -p "$base" || fail "フォルダに保存できません。書き込みできる場所に移してください。"
stage=$(mktemp -d "$base/.setup.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
work="$stage/runtime"
mkdir "$work" "$work/bin"
export TMPDIR="$stage"
echo "1/3　動画解析の道具をダウンロードしています。"
while read -r file sha url; do
    case "$file" in python|node|ffmpeg|*.whl) ;; *) fail "配布一覧が正しくありません。" ;; esac
    [[ "$file" != */* && "$sha" =~ ^[a-f0-9]{64}$ ]] || fail "配布一覧の確認に失敗しました。"
    case "$url" in https://github.com/astral-sh/python-build-standalone/releases/download/*|https://github.com/dfloresc/ffmpeg-macos-builds/releases/download/*|https://files.pythonhosted.org/packages/*|https://nodejs.org/dist/*) ;; *) fail "取得先を確認できません。" ;; esac
    if [[ "$file" == node ]]; then
        node_archive=${url##*/}
        node_dir=${node_archive%.tar.gz}
        [[ "$node_dir" =~ ^node-v[0-9.]+-darwin-(arm64|x64)$ ]] || fail "Node.jsの取得先を確認してください。"
    fi
    echo "  $file"
    curl -q -fsSL --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 20 --max-time 420 -o "$stage/$file" "$url" ||
        fail "ダウンロードできませんでした。通信とダウンロードの許可を確認し、もう一度準備を依頼してください。"
    [[ $(checksum "$stage/$file") == "$sha" ]] || fail "取得したファイルが一致しません。実行を中止しました。"
done < "$lock"
echo "2/3　このフォルダ専用の環境を作っています。"
tar -xzf "$stage/python" -C "$work"
tar -xzf "$stage/node" -C "$work" --strip-components 1 "$node_dir/bin/node" "$node_dir/LICENSE"
mv "$work/LICENSE" "$work/Node-LICENSE"
# Keep the adjacent libraries, upstream licenses and build metadata together.
tar -xf "$stage/ffmpeg" -C "$work" --strip-components 1
[[ -s "$work/LICENSES/ffmpeg/COPYING.GPLv2" && -s "$work/BUILDINFO.txt" ]] ||
    fail "FFmpegの配布情報が不足しています。"
grep -qx 'License: GPL-2.0-or-later' "$work/BUILDINFO.txt" &&
    grep -qx "Architecture: $arch" "$work/BUILDINFO.txt" || fail "FFmpegの構成が一致しません。"
export PIP_CONFIG_FILE=/dev/null
"$work/python/bin/python3" -I -B -m pip --isolated --disable-pip-version-check install --quiet --no-cache-dir --no-compile --no-index --no-deps --target "$work/python/lib/python3.12/site-packages" "$stage"/*.whl
echo "3/3　テスト映像で再生用データと採点を確認しています。"
probe "$work"
echo "$key" > "$work/ready"
[[ ! -e "$dest" ]] || fail "別の初期設定が完了しました。動作確認を依頼してください。"
"$PY" -I -B -c 'import os,sys; os.rename(*sys.argv[1:])' "$work" "$dest"
echo "準備ができました。次は試合の動画を指定してください。"
