"""Versioned transport contract. Replay is shared with the offline review page."""
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE/'rules.json').read_text(encoding='utf8'))
FIELDS = SPEC['fields']


def require(value, message):
    if not value:
        raise ValueError(message)


# These instructions belong to the full production editor. Dropping them
# could change the score or expose footage intended to be obscured.
UNSUPPORTED = frozenset({
    'production','countVersion','countStart','countStarts','countAt','countCue',
    'countCues','countTransitions','mosaicVersion','mosaics','mosaic',
})


def check_features(*inputs):
    pending = list(inputs)
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            require(UNSUPPORTED.isdisjoint(value),
                    '公開版ではカウントの上書き・モザイク・制作設定を扱えません。元の編集環境で確認してください')
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


def rules(m):
    require(m.get('match_format')!='championGame' or 'champion_start_score' in m,
            'チャンピオンゲームの開始点を明記してください')
    r = {k: m.get(k, 0 if k == 'champion_start_score' else None) for k in FIELDS}
    for k, choices in FIELDS.items():
        require(type(r[k]) is type(choices[0]) and r[k] in choices, f'試合設定 {k} を確認してください')
    require(any(all(r[k] in v if isinstance(v, list) else r[k] == v
                    for k,v in mode.items()) for mode in SPEC['modes'])
            and (r['sets_to_win'] > 1 or r['final_set_format'] == 'normal'),
            '試合設定・終了条件の組み合わせを確認してください')
    if 'tb_at' in m:
        require(r['scoring_format']=='setMatch' and r['tiebreak'] and
                m['tb_at']==r['games_per_set']-int(not r['win_by_two']), 'TB開始条件が不正です')
    require(m.get('manualEndConfirmed', False) is r['manual_end'], '手動終了の明示確認が必要です')
    if r['end_reason'] in ('retirement','abandoned','legacyInterrupted'):
        require(m.get('endConfirmed') is True, '途中終了を確認してください')
    retired = m.get('retirement_winner_id')
    require(retired in (m['p1_id'],m['p2_id']) if r['end_reason']=='retirement'
            else retired is None, '棄権時の勝者を確認してください')
    return r


def events(m, ids):
    out = []
    for i,e in enumerate(m.get('champion_events', []), 1):
        pos, kind, player = e['after_point'], e['event_type'], e.get('player_id')
        require(e['event_no']==i and type(e['event_no']) is int and type(pos) is int
                and (out[-1][0] if out else 0)<=pos<=len(m['points'])
                and kind in SPEC['events']
                and (player in ids if kind.startswith('participant') else player is None)
                and (kind!='sessionEnded' or i==len(m['champion_events']) and pos==len(m['points'])),
                'チャンピオンゲームの操作履歴が不正です')
        out.append([pos,kind,player])
    require(bool(out and out[-1][1]=='sessionEnded') if m['match_format']=='championGame'
            else not out, '終了操作を確認してください')
    return out


def replay(settings, ids, first, points, transitions=(), actions=()):
    payload = [settings, ids, first, points, list(transitions), actions]
    try:
        proc = subprocess.run(['node', str(HERE/'replay.js')], capture_output=True,
                              input=json.dumps(payload), text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError('採点できません。Node.js 18以上と同梱の replay.js を確認してください') from error
    return json.loads(proc.stdout)
