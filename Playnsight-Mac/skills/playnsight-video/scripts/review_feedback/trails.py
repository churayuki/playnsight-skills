"""Join reviewed hit styles to original V2 coordinates without modifying either input."""
import argparse
import json
from pathlib import Path

COLORS = dict(yellow='#ffeb45', red='#ff534e', blue='#3199ff', mint='#47ffcb',
              pink='#ff7bc4', white='#ffffff')

def check(ok, msg):
    if not ok:
        raise ValueError(msg)

def join(base, draft):
    plan = draft.get('trailPlan') or {}
    check(draft.get('format') == 'match-studio-1' and
          base['source'] == draft['source'] == plan.get('source') and
          draft['parent'] == base['parent'] and plan.get('unit') == '1/600s',
          '同じ試合の最新版の画面から全件JSONを保存してください')
    check(len(base['points']) == len(draft['points']) == len(plan['points']), 'ポイント数が不一致です')
    tracks = {x['id']: x for x in base['shots']}
    check(len(tracks) == len(base['shots']), '元の打球IDが重複しています')
    seen = set()
    rows = []
    for b,q,p in zip(base['points'],draft['points'],plan['points']):
        check(b['id'] == q['id'] == p['id'] and len(q['hits']) == len(p['hits']), '打球の版を確認してください')
        check(set(b['ids']) <= {h['id'] for h in q['hits']}, '原本の打球IDが欠けています')
        for h,style in zip(q['hits'],p['hits']):
            key = h['id']
            check(key not in seen and all(h[k]==style[k] for k in ('id','type','time','role')), '打球の不一致 '+key)
            seen.add(key)
            x = tracks.get(key)
            check((x is None and key.startswith('add-') and key not in b['ids']) or
                  (x is not None and key in b['ids'] and x['point']==q['id']), '打球の対応を確認 '+key)
            check(style['sourceTime']==(x['time'] if x else None), '原本時刻が不一致 '+key)
            check(style['color'] in COLORS and style['hex']==COLORS[style['color']] and
                  (not h.get('color') or h['color']==style['color']), '軌跡の色が不一致 '+key)
            valid = bool(x and h['show'] and h['role']!='skip' and
                         abs(h['time']-x['time'])<=.08 and any(len(line)>1 for line in x['segments']))
            check(style['visible'] is valid,'描画の指定が不一致 '+key)
            rows.append(dict(style,point=q['id'],sourceIn=q['start'],sourceOut=q['stop'],
                             player=x.get('player') if x else None,
                             segments=x['segments'] if valid else []))
    return dict(source=base['source'],unit=plan['unit'],width=1920,height=1080,hits=rows)
