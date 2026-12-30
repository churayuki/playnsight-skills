"""Cut the original footage of one confirmed Playnsight match into a new local MP4."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

import scoreboard
import timeline

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'playnsight-video/scripts'))
import footage
import match
from footage import read, require

RATE = 48000
FPS = (24, 25, 30, 50, 60)


def streams(path):
    return json.loads(sp.check_output(['ffprobe', '-v', 'error', '-show_streams',
                                       '-of', 'json', str(path)]))['streams']


def source_format(meta):
    video = next(s for s in streams(meta['path']) if s['index'] == meta['videoIndex'])
    require(video.get('color_transfer') not in ('smpte2084', 'arib-std-b67') and
            video.get('color_primaries') not in ('bt2020','smpte431','smpte432') and
            video.get('color_space') not in ('bt2020nc','bt2020c') and
            not any('DOVI' in i.get('side_data_type', '') for i in video.get('side_data_list', [])),
            'HDR・広色域の書き出しは未対応です。原本を保持したまま停止しました。')
    require(meta['rotation'] % 90 == 0 and video.get('sample_aspect_ratio') in (None, '1:1', 'N/A'),
            '映像の回転角度または画素の縦横比に未対応です')
    w, h = meta['width'], meta['height']
    if meta['rotation'] % 180:
        w, h = h, w
    rate = next((float(Fraction(r)) for r in (meta['fps'], meta['nominal'])
                 if r and r not in ('N/A', '0/0', '0/1')), 30)
    return w, h, min(FPS, key=lambda f: abs(f-rate))


def plan(root, meta, fps, mute=False, no_score=False, names=None):
    final = root/'確定版'
    report = read(final/'analysis.json')
    match.rules.check_features(report)
    raw = (final/'playnsight-v5.json').read_bytes()
    backup = json.loads(raw.decode('utf-8-sig'))
    match.rules.check_features(backup)
    # Reapply the submitted patch to the immutable review edition. In particular,
    # v5 alone cannot detect a changed start/stop or a different source file.
    base, cfg, _, result = match.checked_review(root, meta, read(final/'corrections.json'))
    require(report['source'] == base['source'] and report['matchId'] == base['matchId'] and
            report['config'] == cfg and all(report[k] == v for k, v in result.items()) and
            report['status'] == 'confirmed' and not any(report.get(k) for k in ('conflicts','unresolved','hold')),
            '確定した試合と修正内容が一致しません')
    expected = match.v5(cfg, result['points'], base['matchId'])
    require(all(backup.get(k) == v for k, v in expected.items() if k != 'exported_at'),
            '確定版とv5の試合が一致しません')
    policy = read(root/'work/input-policy.json')
    mask = policy['mask']
    require(type(policy['muted']) is bool and cfg.get('muted') is policy['muted'] and
            cfg.get('mask') == mask and (mask is None or re.fullmatch(r'[0-9]+:[0-9]+:[0-9]+:[0-9]+', mask)),
            '解析時の消音・マスク指定が一致しません')
    footage.validate_mask(meta, mask)
    proxy = root/'work/proxy-settings.json'
    if proxy.exists():
        require(read(proxy) == dict(mask=mask, muted=policy['muted'], sampleHash=meta['sampleHash']),
                '確認動画と原本の消音・マスク設定が一致しません')
    edit = timeline.build(report, backup, fps)
    edit.update(v5Sha256=hashlib.sha256(raw).hexdigest(), mask=mask,
                audio=bool(meta['audio'] and not mute and not policy['muted']))
    if not no_score:
        edit['scoreboard'] = scoreboard.states(edit, report, backup['matches'][0], names)
    return edit


def selection(points):
    # Keep expression nesting logarithmic even for long matches.
    terms = [f"between(n,{p['sourceInFrame']},{p['sourceOutFrame']-1})" for p in points]
    while len(terms) > 1:
        terms = ['('+'+'.join(terms[i:i+2])+')' for i in range(0, len(terms), 2)]
    return terms[0]


def encode(folder, meta, edit, width, height):
    fps = edit['fps']
    keep = selection(edit['points'])
    args = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', meta['path']]
    video = (f"[0:{meta['videoIndex']}]fps={fps}:start_time=0,select='{keep}',"
             f"settb=1/{fps},setpts=N,pad=ceil(iw/2)*2:ceil(ih/2)*2,setsar=1")
    if edit['mask']:
        x, y, w, h = map(int, edit['mask'].split(':'))
        require(x < width and y < height and w and h, '黒塗りの範囲を確認してください')
        video += f',drawbox={x}:{y}:{w}:{h}:color=black:t=fill'
    if 'scoreboard' in edit:
        scoreboard.track(folder, edit, width, height)
        args += ['-f', 'concat', '-safe', '0', '-i', 'score.ffconcat']
        margin = 2*max(1, round(min(width, height)/60))
        video += f'[cut];[cut][1:v]overlay={margin}:{margin}:eof_action=repeat'
    graph = video+'[v]'
    if edit['audio']:
        # Each audio packet now spans exactly one CFR frame. Use the same
        # half-open frame indices on both streams, without per-cut AAC priming.
        size = RATE//fps
        end = edit['points'][-1]['sourceOutFrame']*size
        graph += (f';[0:a:0]aresample={RATE}:async=1:first_pts=0,apad=whole_len={end},'
                  f"atrim=end_sample={end},asetnsamples=n={size},aselect='{keep}',"
                  f'asettb=1/{RATE},asetpts=N[a]')
    args += ['-filter_complex', graph, '-map', '[v]', '-c:v', 'libx264', '-preset', 'veryfast',
             '-crf', '18', '-r', str(fps), '-pix_fmt', 'yuv420p']
    if edit['audio']:
        args += ['-map', '[a]', '-c:a', 'aac', '-b:a', '192k', '-ac', '2']
    sp.run([*args, '-map_metadata', '-1', '-map_chapters', '-1', '-movflags', '+faststart',
            'render.mp4'], cwd=folder, check=True)


def verify(path, edit, width, height):
    tracks = streams(path)
    video = next(s for s in tracks if s['codec_type'] == 'video')
    audio = [s for s in tracks if s['codec_type'] == 'audio']
    duration = edit['frames']/edit['fps']
    require(video['codec_name'] == 'h264' and video['pix_fmt'] == 'yuv420p' and
            (video['width'], video['height']) == (width+width%2, height+height%2) and
            not any(t.get('rotation') for t in video.get('side_data_list', [])) and
            Fraction(video['avg_frame_rate']) == edit['fps'] and int(video['nb_frames']) == edit['frames'] and
            float(video['start_time']) == 0 and abs(float(video['duration'])-duration) < .001,
            '映像の向き・フレーム数・長さが編集表と一致しません')
    require(len(audio) == int(edit['audio']) and (not audio or
            (audio[0]['codec_name'] == 'aac' and abs(float(audio[0]['start_time'])) < .001 and
             abs(float(audio[0]['duration'])-duration) < .025)), '現地音の長さまたは開始位置を確認してください')


def export(root, *, mute=False, no_score=False, names=None, fps=None):
    root = root.resolve()
    meta = footage.check(root)
    require(Path(meta['path']).is_absolute(), '原本の絶対パスを確認してください')
    w, h, auto = source_format(meta)
    edit = plan(root, meta, fps or auto, mute, no_score, names)
    dest = root/'動画'
    require(not dest.is_symlink(), '保存先のフォルダを確認してください')
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest, prefix='.export-') as tmp:
        folder = Path(tmp)
        encode(folder, meta, edit, w, h)
        movie = folder/'render.mp4'
        verify(movie, edit, w, h)
        require(footage.check(root) == meta, '書き出し中に原本が変わりました')
        # Publish both files together. A disk-full failure leaves no apparent result.
        ready = folder/'ready'
        ready.mkdir()
        footage.write(ready/'timeline.json', edit)
        name = 'スコア付き.mp4' if not no_score else '本編.mp4'
        movie.rename(ready/name)
        out = dest/('試合-'+folder.name.removeprefix('.export-'))
        require(not out.exists(), '同名の動画フォルダがあります。再実行してください')
        ready.rename(out)
        result = out/name
    return dict(movie=str(result), frames=edit['frames'], fps=edit['fps'], audio=edit['audio'],
                score=not no_score,
                noPostRoll=[p['id'] for p in edit['points'] if p['scoreSwitchFrame'] == p['outFrame']],
                masked=bool(edit['mask']), seconds=round(edit['frames']/edit['fps'], 3))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--mute', action='store_true')
    parser.add_argument('--fps', type=int, choices=FPS)
    display = parser.add_mutually_exclusive_group()
    display.add_argument('--no-score', action='store_true')
    display.add_argument('--names', nargs=2, metavar=('P1','P2'))
    try:
        print(json.dumps(export(**vars(parser.parse_args())), ensure_ascii=False))
    except sp.CalledProcessError:
        sys.exit('映像または音声を処理できません。原本の形式・ドライブの接続・空き容量を確認し、同じ試合から再開してください。')
    except (OSError, ValueError, TypeError, KeyError, IndexError, StopIteration, ZeroDivisionError) as error:
        sys.exit(f'動画の書き出しを中止しました。{error}')
