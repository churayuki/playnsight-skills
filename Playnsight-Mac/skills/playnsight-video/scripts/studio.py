"""Match Studio 02 → verified v5. Never infer rules from observed game scores."""
import argparse
from pathlib import Path
import json

import match
from footage import read, require


def settings(base, recording):
    src=base['config']
    require(recording['mode'] in ('set','timed','tb') and type(recording['tiebreak']) is bool,
            'Studioは2人用です。試合形式とTB有無を明示してください')
    cfg=dict(recording,me=src['names']['b'],opponent=src['names']['r'],started=src['started'],
             evidence='Match Studio 02')
    r=match.settings(cfg)
    require(r['input_mode']=='detailed','Studioは詳細入力用です。簡易入力では review-v2.html を使用してください')
    if cfg['mode']!='tb':
        require((r['games_per_set'],r['win_by_two'],r['deuce_rule'])==
                (src['games'],src['lead']==2,'advantage' if src['deuceRule']=='ad' else src['deuceRule'])
                and src['lead'] in (1,2),'ゲーム数・差・デュースの指定が異なります')
    if r['tiebreak'] and not r['manual_end']:
        require(src['tiebreakTarget']==r['tb_points'] and
                src['tiebreakLead']==(2 if r['tb_win_by_two'] else 1),'TBの目標点・差が異なります')
    return cfg


def preview(base):
    recording=base['config']['recording']
    require(recording['source']==base['source'],'設定の版を確認してください')
    return match.inputs(settings(base,recording),base['points'])


def preview_script(base):
    params=json.dumps(preview(base),ensure_ascii=False).replace('<',r'\u003c')
    return ('const recording='+params+';\n'+(match.rules.HERE/'replay.js').read_text(encoding='utf8')
            +(match.HOME/'assets/studio-score.js').read_text(encoding='utf8'))


def convert(base,answer,recording):
    match.rules.check_features(base,answer,recording)
    require(not answer.get('draft') and not answer.get('holds') and answer.get('confirmed',True) is True
            and answer.get('status','confirmed')=='confirmed','下書きや保留中の試合は変換できません')
    require(answer['format']=='match-studio-1' and answer['source']==base['source']
            and answer['parent']==base['parent'] and recording['source']==base['source']
            and len(base['points'])==len(answer['points'])==len(answer['check'])>0,
            '版・点数が異なります')
    require(answer.get('structure') is True and not any(answer.get(k) for k in ('invalid','unresolved','conflicts')),
            '区切りの未確認または未解決の判定があります')
    cfg=settings(base,recording)
    if 'recording' in base['config']:
        require(base['config']['recording']==recording,'確認画面と設定が異なります')
    require(answer['names']==base['config']['names'] and answer['started']==cfg['started'][:16],
            '選手または開始日時の変更を確認し、同じ設定で再確認してください')
    groups={p['videoGame']:(p['set'],p['game'],p['tiebreak']) for p in base['points']}
    rows=[]
    for i,(b,p,q) in enumerate(zip(base['points'],answer['points'],answer['check']),1):
        require(all(type(x['id']) is int for x in (b,p,q)) and b['id']==p['id']==q['id']==i
                and p.get('confirmed',True) is True and p.get('status','confirmed')=='confirmed'
                and not any(p.get(k) for k in ('conflicts','invalid','unresolved','draft')) and p['included'] is True and p['hold'] is False
                and q['issues']==[] and p['game'] in groups and set(b['ids'])<={h['id'] for h in p['hits']},
                f'#{i} 除外・保留・未解決・打球IDを確認してください')
        rows.append({k:p[k] for k in ['id',*match.EDIT] if k in p})
    match.validate(cfg,rows,base['duration'])
    result=match.replay(cfg,rows)
    require(not result['invalid'],str(result['invalid']))
    for p,row in zip(answer['points'],result['points']):
        require(groups[p['game']]==(row['set'],row['game'],row['tiebreak']),
                f"#{row['id']} ゲーム境界またはTBが一致しません")
    require(recording['matchId'] and base.get('matchId',recording['matchId'])==recording['matchId'],
            '元の試合IDを確認してください')
    if any(p['tiebreak'] for p in result['points']):
        expected='partial' if result['points'][-1]['tiebreak'] and not result['points'][-1]['gameWon'] else 'complete'
        require(answer.get('tb')==expected, 'TB終了状態を確認してください')
    data=match.v5(cfg,result['points'],recording['matchId'])
    if cfg.get('gameTransitions') or cfg.get('contactNotes'):
        from prepare import prepare
        prepare(data,None,'dev')
    return data


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    for key in ('base','answer','recording','out'):
        cli.add_argument(key,type=Path)
    args=cli.parse_args()
    try:
        data=convert(read(args.base),read(args.answer),read(args.recording))
    except (ValueError,KeyError,TypeError,IndexError,OSError) as error:
        cli.exit(1,f'変換を中止しました。{error}\n')
    with args.out.open('x',encoding='utf8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
