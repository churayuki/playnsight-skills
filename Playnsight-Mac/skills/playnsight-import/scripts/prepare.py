"""Build one offline Playnsight import link. No accounts, credentials or network."""
import argparse
import base64
import hashlib
import json
import io
import subprocess
import re
import sys
from datetime import datetime
from pathlib import Path

from rules import SPEC, rules, events, require, replay, check_features

SHOTS, COURSES, RESULTS, REASONS = (SPEC[k] for k in ('shots','courses','results','reasons'))


class SupportRequired(ValueError):
    """A valid match still needs the receiving app's capability confirmed."""
    def __init__(self, transport, message):
        super().__init__(message)
        self.transport = transport


def prepare(data, me, env, *, target_version=None, target_file_version=None):
    """Return a QR URI (str) or the complete .playnsight file (bytes), plus the preview."""
    require(type(data.get('version')) is int and data['version'] == 5
            and isinstance(data.get('matches'), list) and len(data['matches']) == 1, 'v5の1試合を指定してください')
    check_features(data)
    m = data['matches'][0]
    for obj in (data, m, data.get('review', {}), m.get('review', {})):
        require(obj.get('status', 'confirmed') == 'confirmed' and obj.get('importable', True) is True
                and obj.get('confirmed', True) is True
                and not any(obj.get(k) for k in ('conflicts', 'unresolved', 'invalid', 'ids', 'hold', 'holds', 'draft')),
                '暫定版または未解決の判定があります')
    r = rules(m)
    n, target, margin = m['games_per_set'], m['sets_to_win'], m['win_by_two']
    deuce, scoring = m['deuce_rule'], m['scoring_format']
    tb_points, tb_margin, manual = m['tb_points'], m['tb_win_by_two'], m['manual_end']
    tb_only = scoring == 'tiebreakOnly'
    timed = m['session_mode'] == 'timedSetSession'
    multi = m['match_format'] == 'championGame'
    require(m['imported_read_only'] is False, '読み取り専用です')
    require(all(obj.get('owner_is_participant', me is not None) is (me is not None)
                for obj in (data, m)), '記録者と出場者の指定が一致しません')
    require(not m.get('video_meta'), '再出力には元の確定版を使用してください')
    require(not any(m.get(k) for k in ['shared_match_id', 'shared_source_key',
                'imported_by_name', 'youtube_video_id']),
            '共有済みまたは未対応の試合です')
    require(re.fullmatch(r'[A-Za-z0-9_-]{1,96}', m['id']), '試合IDを確認してください')
    ids = [m['p1_id'], m['p2_id']]
    names = [m['p1_name'], m['p2_name']]
    roster = m.get('participants')
    if multi:
        require(isinstance(roster,list) and 3<=len(roster)<=5, '参加者を確認してください')
        ids += [x['player_id'] for x in roster[2:]]
        names += [x['player_name'] for x in roster[2:]]
    if roster is not None:
        require(len(roster)==len(ids) and all(x['player_id']==ids[i] and x['player_name']==names[i]
                and x['slot_order']==i and x.get('handedness') in (None,'left','right')
                for i,x in enumerate(roster)), '参加順を確認してください')
    for player, name in zip(ids, names):
        require(re.fullmatch('[a-zA-Z0-9_-]{1,16}', player) and name.strip() == name
                and 0 < len(name.encode('utf-16-le')) <= 120 and not re.search(
                    r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]', name), '選手情報が不正です')
    require(len(set(ids))==len(ids) and (me is None or type(me) is int and 1<=me<=len(ids)) and env in ('dev', 'prod'), '選手または環境を確認してください')
    start, end = [m[k] for k in ('started_at', 'completed_at')]
    if me is not None or start is not None or end is not None:
        for date in (start, end):
            require(isinstance(date, str) and re.fullmatch(r'20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}(?:\d{3})?', date)
                    and not (len(date) == 26 and date.endswith('000')), '端末のローカル日時を指定してください')
        require(datetime.fromisoformat(start) <= datetime.fromisoformat(end), '時刻の順序が不正です')
    pts = m['points']
    require(isinstance(pts, list) and 1 <= len(pts) <= SPEC['maxFilePoints'],
            f"試合ファイルは1〜{SPEC['maxFilePoints']}ポイントです。得点を削らず発行を停止してください")
    server = ids.index(m['first_server_id'])
    if multi:
        require(ids==list('abcde'[:len(ids)]) and server==0, '参加順と先頭IDを確認してください')
    actions = events(m,ids)
    extra = [[i,p['rally']] for i,p in enumerate(pts) if not 0<=p['rally']<=255]
    v4 = (multi or n==8 or deuce=='advantage' or not r['tiebreak']
          or r['final_set_format']!='normal' or r['input_mode']!='detailed' or bool(extra)
          or (not tb_only and (tb_points!=7 or not tb_margin))
          or r['end_reason'] in ('legacyInterrupted','retirement','abandoned'))
    v3 = not v4 and (deuce=='semiAd' or tb_only)
    revision = m.get('revision', 1)
    require(type(revision) is int and 1 <= revision <= 2147483647 and (not timed or target == 1),
            '版番号またはセット数を確認してください')
    transitions, contacts = {}, []
    extended = (v4 or v3 or me is None or target != 1 or margin or revision != 1
                or m.get('gameTransitions') or m.get('contactNotes'))
    if extended or len(pts)>SPEC['maxPoints']:
        require(data.get('status') == 'confirmed' and data.get('importable') is True
                and data.get('conflicts') == [] and m.get('pointCount') == len(pts)
                and type(m['pointCount']) is int and isinstance(m.get('gameTransitions'), list)
                and isinstance(m.get('contactNotes'), list), '確定状態・全点数・例外一覧を確認してください')
    if multi or tb_only or deuce!='noAd':
        require(m['gameTransitions'] == [], 'セミアド・独立タイブレークの例外ゲーム移行は未対応です')
    for t in m.get('gameTransitions', []):
        key = (t['set'], t['game'])
        end_pt, observed = t['after_pt'], t['observed_points']
        require(t['confirmed'] is True and t['basis'] == 'userReported' and t['awarded_to'] in ids
                and isinstance(observed, list) and len(observed) == 2
                and all(type(x) is int and 0 <= x <= len(pts) for x in (*key, end_pt, *observed))
                and min(key) > 0 and end_pt > 0 and key not in transitions
                and all(row[2] < end_pt for row in transitions.values()), '確認済みゲーム移行が不正です')
        transitions[key] = [*key, end_pt, ids.index(t['awarded_to']), *observed]
    for note in m.get('contactNotes', []):
        i, count = note['pt'], note['candidates']
        require(note['confirmed'] is True and type(i) is int and 1 <= i <= len(pts)
                and type(count) is int and 0 <= count <= 255 and 0<=pts[i-1]['rally']<=255 and count != pts[i-1]['rally']
                and (not contacts or contacts[-1][0] < i), '接触候補の注記を確認してください')
        contacts.append([i, pts[i-1]['rally'], count])
    header = [m['id'], *ids[:2], *names[:2], start, end, n, timed, server, None if me is None else me-1]
    if extended:
        header.extend([target, margin, len(pts), list(transitions.values()), contacts, revision])
    if v3:
        header.extend([deuce, scoring, tb_points, tb_margin, manual])
    if v4:
        header.extend([list(r.values()), [[a,b,x.get('handedness')] for a,b,x in zip(ids,names,roster or [])] if multi else [],
                       actions,extra,m.get('retirement_winner_id')])
    raw = bytearray(json.dumps(header, ensure_ascii=False, separators=(',', ':')).encode() + b'\n')
    rows = []
    stats = [dict.fromkeys(RESULTS[:-1], 0) for _ in ids]
    for index, p in enumerate(pts, 1):
        why = f'#{index} のポイント情報を確認してください'
        require(not any(p.get(k) for k in ('unresolved', 'conflicts', 'invalid', 'hold', 'draft'))
                and p.get('importable', True) is True and p.get('confirmed', True) is True and p.get('status', 'confirmed') == 'confirmed', why)
        server, receiver = ids.index(p['server']), ids.index(p['receiver'])
        require(p['pt'] == index and type(p['pt']) is int and server!=receiver
                and p['scorer'] in ('s','r') and type(p['dp']) is bool, why)
        svc, rally, result = p['service'], p['rally'], p['score_type']
        require(type(svc) is int and svc in (1, 2) and type(rally) is int and -1<=rally<2**53
                and result in RESULTS, why)
        won = p['scorer']=='s'
        winner = server if won else receiver
        require(p.get('winner', ids[winner]) == ids[winner], why)
        rows.append(dict(p, winner=ids[winner], result=result))
        if result:
            stats[winner if result in 'wsl' else receiver if won else server][result] += 1
        raw.extend([(server if not multi else 0) | (svc-1)<<1 | int(won)<<2 | int(p['dp'])<<3 | RESULTS.index(result)<<4,
                    rally if 0<=rally<=255 else 0, SHOTS.index(p['win_shot_type'])<<4 | SHOTS.index(p['error_type']),
                    REASONS.index(p['ue_reason'])<<4 | COURSES.index(p['course'])])
        if multi:
            raw.append(server<<4 | receiver)
    progress = replay(r,ids,m['first_server_id'],rows,transitions.values(),actions)
    for i,(p,q) in enumerate(zip(pts,progress['rows']),1):
        require(not q['errors'] and p['dp'] is q['dp'], f"#{i} {q['errors'] or 'DP'}")
    sets,totals,tb_scores = (progress[k] for k in ('sets','totals','tiebreaks'))
    tb_scores = {int(k):v for k,v in tb_scores.items()}
    require(m.get('sets', sets) == sets and m.get('totals', totals) == totals
            and m.get('stats', stats) == stats, '入力されたセット・得点・スタッツが再計算結果と一致しません')
    scheme = 'com.lagrangeapps.playnsight' + ('.dev' if env == 'dev' else '')
    digest = hashlib.sha256(raw).hexdigest()[:16]
    version = 'v4' if v4 else 'v3' if v3 else 'v2' if extended else 'v1'
    link = f'{scheme}://match-import/{version}/{digest}#' + base64.urlsafe_b64encode(raw).decode().rstrip('=')
    overflow = len(pts)>SPEC['maxPoints'] or len(link)>SPEC['maxLink']
    if overflow:
        # No paths, remote account identifiers or unvalidated backup fields.
        prefix=f"{SPEC['fileMagic']}/{SPEC['fileVersion']} {scheme} {version}\n".encode('ascii')
        checksum=hashlib.sha256(prefix+raw).hexdigest().encode('ascii')
        payload=prefix+checksum+b'\n'+raw
        require(len(payload)<=SPEC['maxFileBytes'], '試合ファイルの容量超過です。得点を削らず発行を停止してください')
        if env!='dev' and target_file_version!=SPEC['fileVersion']:
            raise SupportRequired('file', '.playnsight 対応版が必要です。アプリの設定で「解析した試合のファイルを開く」を確認してください。')
    else:
        target = target_version if target_version is not None else (SPEC['version'] if env=='dev' else 3)
        if v4 and target != SPEC['version']:
            reason = 'タイブレークなしの保存には' if not r['tiebreak'] else 'この試合の保存には'
            raise SupportRequired('qr', f'{reason}QR v4 対応版が必要です。受取端末の設定で「解析した試合のリンクを貼り付ける」の'
                             '下に「QR v1–v4」があるか確認してください。未対応ならアプリの更新まで発行を保留してください。')
        require(type(target) is int and int(version[1:])<=target<=SPEC['version'],
                f'{version} 対応版に更新してください。配信未確認の端末向けには発行できません')
        payload=link
    return payload, dict(environment=env, match=m['id'], players=names, self=None if me is None else names[me-1],
                      transport='file' if overflow else 'qr',
                      fileVersion=SPEC['fileVersion'] if overflow else None,
                      version=version, revision=revision, stats=stats, tiebreaks=tb_scores,
                      transitions=list(transitions.values()), contacts=contacts,
                      started=start, sets=sets, points=len(pts), totals=totals,
                      timed=timed, check=digest[:8], registered=False,
                      rules=r, deuce_rule=deuce, scoring_format=scoring, manual_end=manual,
                      tb_points=tb_points, tb_win_by_two=tb_margin, end_reason=m['end_reason'])


def write_payload(payload, summary, out, link_path):
    """Write only the format validated by prepare, preserving any existing files."""
    if summary['transport']=='file':
        if out or link_path:
            dest=(out or link_path).with_suffix('.playnsight')
            require(not any(p and p.exists() for p in (out,link_path)),
                    '出力先に別のQRまたはリンクがあります。新しい場所を選択してください')
            with dest.open('xb') as f:
                f.write(payload)
            summary['fileName']=dest.name
        return
    link=payload
    if out:
        try:
            import qrcode
            buf = io.BytesIO()
            qrcode.make(link, box_size=10, border=5).save(buf, format='PNG')
            png = buf.getvalue()
        except ImportError:
            if sys.platform != 'darwin':
                raise
            png = subprocess.check_output(
                ['/usr/bin/swift', str(Path(__file__).with_name('qr.swift'))],
                input=link.encode('ascii'))
        require(png.startswith(b'\x89PNG'), 'QRコードを生成できませんでした')
        with out.open('xb') as f:
            f.write(png)
    if link_path:
        with link_path.open('x', encoding='utf-8') as f:
            f.write(link)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('file', type=Path)
    role = parser.add_mutually_exclusive_group(required=True)
    role.add_argument('--self', type=int, choices=range(1,6))
    role.add_argument('--observer', action='store_true', help='Neither player is the importer')
    parser.add_argument('--target-version', type=int, choices=range(1,SPEC['version']+1), help='Maximum QR version verified on the receiving build')
    parser.add_argument('--target-file-version',type=int,choices=[SPEC['fileVersion']],
                        help='Confirmed support for .playnsight files on the receiving build')
    parser.add_argument('--env', choices=['dev','prod'], required=True)
    parser.add_argument('--out', type=Path, help='New QR PNG (omit for dry-run)')
    parser.add_argument('--link', type=Path, help='New text file for clipboard import')
    args = parser.parse_args()
    try:
        require(args.file.stat().st_size <= 8000000, 'ファイルが大きすぎます')
        payload, summary = prepare(json.loads(args.file.read_text(encoding='utf-8-sig')), args.self, args.env,
                                target_version=args.target_version, target_file_version=args.target_file_version)
        write_payload(payload, summary, args.out, args.link)
        print(json.dumps(summary, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, ImportError, subprocess.CalledProcessError) as err:
        if isinstance(err, subprocess.CalledProcessError):
            sys.exit('Macでの画像生成に失敗しました。--link のみで出力するか、qrcode[pil] を使ってください。')
        sys.exit(f'作成を中止しました ({type(err).__name__}) ' +
                 (str(err) if isinstance(err, (ValueError, OSError, ImportError)) else '入力形式を確認してください'))


if __name__ == '__main__':
    main()
