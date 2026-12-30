"""Create immutable review editions, validate corrections, export Playnsight v5."""
import argparse
import base64
import csv
from datetime import datetime, timedelta
import hashlib
import html
import json
import math
import os
import stat
import re
from pathlib import Path
import subprocess
import sys
import tempfile

from serve import estimate
from footage import check, read, write, require

HOME=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HOME.parent/'playnsight-import/scripts'))
import rules
from measurements import measured_file, observations, point_values

IDS=['b','r']
SHOTS=dict(zip(rules.SPEC['shots'][1:],
               'フォア バック フォアスライス バックスライス フォアボレー バックボレー フォアアプローチ バックアプローチ スマッシュ フォアドロップ バックドロップ フォアロブ バックロブ サーブ'.split()))
RESULTS=dict(zip(rules.SPEC['results'][:-1],'ウィナー 通常ミス 強制ミス プレッシャーエラー ラッキー エース ダブルフォルト'.split()))
REASONS=dict(zip(rules.SPEC['reasons'][1:],'ネット ワイド ロング ワイド＋ロング'.split()))
COURSES={i+j:side+'・'+name for i,side in zip('da',['デュース','アド'])
         for j,name in zip('sxcb',['ストレート','クロス','センター','ボディ'])}
FIELDS={'server':IDS,'winner':IDS,'service':[1,2],'result':RESULTS,
        'win_shot_type':SHOTS,'error_type':SHOTS,'course':COURSES,'ue_reason':REASONS}
EXTRA=['rally','start','end','stop','memo']
EDIT=set(FIELDS)|set(EXTRA)
LEGEND=dict(result=RESULTS,win_shot_type=SHOTS,error_type=SHOTS,course=COURSES,ue_reason=REASONS)


def digest(d):
    return hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def roster(c):
    if c.get('match_format')=='championGame':
        players=c['participants']
        require(3<=len(players)<=5 and [x['player_id'] for x in players]==list('abcde'[:len(players)]),
                'チャンピオンゲームは参加順にa〜eを指定してください')
        return {x['player_id']:x['player_name'] for x in players}
    return dict(b=c['me'],r=c['opponent'])


def settings(c):
    mode=c.get('mode')
    require(not any(k in c for k in ('tieBreak','tie_break','deuceRule','winByTwo','tbPoints','tbWinByTwo','gamesPerSet','setsToWin',
            'sessionMode','finalSetFormat','scoringFormat','inputMode','manualEnd','endReason','tiebreakTarget','lead')),
            '採点設定はv5のキーで指定してください')
    require(mode in ('timed','set','tb','champion'), 'mode を確認してください')
    multi,solo=mode=='champion',mode=='tb'
    require(solo or multi or type(c.get('tiebreak')) is bool,'TB有無を確認して tiebreak に明記してください')
    require(not multi or 'champion_start_score' in c,'開始点を明記してください')
    manual=c.get('manual_end',False)
    base=dict(match_format='championGame' if multi else 'singles2',
              games_per_set=6 if solo or multi else c.get('games'),sets_to_win=1,
              deuce_rule='noAd',win_by_two=solo or multi,tiebreak=True,tb_points=7,tb_win_by_two=True,
              scoring_format='tiebreakOnly' if solo else 'setMatch',input_mode='detailed',
              session_mode={'timed':'timedSetSession','tb':'tiebreakOnly'}.get(mode,'firstToSets'),
              end_reason='legacyManual' if manual else 'timeLimit' if mode=='timed' else 'normal',
              manual_end=False,final_set_format='normal',champion_start_score=0)
    for k in ('match_format','games_per_set','session_mode','scoring_format'):
        require(c.get(k,base[k])==base[k],f'{k} がmodeまたはgamesと不一致です')
    return rules.rules({**base,**c,'p1_id':'b','p2_id':'r'})


def validate(c,rows,duration):
    rules.check_features(c,rows)
    r=settings(c)
    names=roster(dict(c,match_format=r['match_format']))
    fields=dict(FIELDS,server=names,winner=names)
    if len(names)>2:fields['receiver']=names
    if r['input_mode']=='simple':fields['result']=['','s','d']
    for name in [*names.values(),c.get('evidence')]:
        require(isinstance(name,str) and name.strip() and name.strip()==name,'名前と根拠を確認してください')
    for name in names.values():
        require(len(name.encode('utf-16-le'))<=120 and not re.search(r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]',name),'選手名を確認してください')
    if c.get('started'):
        require(isinstance(c['started'],str) and re.fullmatch(r'20\d\d-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d{1,3})?)?',c['started']),'開始日時を確認してください')
        dt=datetime.fromisoformat(c['started'])
        require(dt.tzinfo is None and 'T' in c['started'],'開始は現地日時 YYYY-MM-DDTHH:MM:SS')
    require(isinstance(rows,list) and len(rows)>0,'ポイントがありません')
    prev=0
    for n,p in enumerate(rows,1):
        require(isinstance(p,dict),f'#{n} ポイント形式')
        require(type(p.get('id')) is int and p['id']==n,f'#{n} 連番を確認してください')
        for k,values in fields.items():
            val=p.get(k,'')
            require((val=='' and k not in ('server','receiver','winner','service','result')) or
                    (val in values and (k!='service' or type(val) is int)),f'#{n} {k}')
        require(isinstance(p.get('note',''),str) and isinstance(p.get('flags',{}),dict),f'#{n} 根拠と要確認項目')
        require(type(p.get('rally')) is int and -1<=p['rally']<2**53,f'#{n} 打数')
        require(isinstance(p.get('memo',''),str) and len(p.get('memo',''))<=3000,f'#{n} メモ')
        require(all(type(p.get(k)) in (float,int) and math.isfinite(p[k]) for k in ('start','end','stop'))
                and prev<=p['start']<p['end']<=p['stop']<=duration+.001,f'#{n} 区間の重複または範囲外')
        if p.get('flight'):
            flight=p['flight']
            require(p['start']<=flight['hit']<flight['bounce']<=p['stop'],f'#{n} サーブの時刻を確認してください')
            require(p['result']!='d' and 'speedKmh' not in p.get('measurements',{}),f'#{n} 有効サーブの初速を確認してください')
            point_values(dict(p,speed=estimate(**flight)))
        else:
            point_values(p)
        prev=p['stop']


def inputs(c, rows):
    r=settings(c)
    names=roster(dict(c,match_format=r['match_format']))
    first=c.get('first_server_id',next(iter(names)) if len(names)>2 else rows[0]['server'])
    require(first in names and (len(names)==2 or first=='a'),'初期サーバーを確認してください')
    actions=rules.events(dict(c,points=rows,match_format=r['match_format']),list(names))
    transitions=[[t['set'],t['game'],t['after_pt'],list(names).index(t['awarded_to']),*t['observed_points']]
                 for t in c.get('gameTransitions',[])]
    return dict(rules=r,names=names,first=first,actions=actions,transitions=transitions)


def replay(c,rows):
    params=inputs(c,rows)
    out=rules.replay(params['rules'],list(params['names']),params['first'],rows,
                     params['transitions'],params['actions'])
    invalid=[]; scored=[]
    for p,q in zip(rows,out.pop('rows')):
        errors=q.pop('errors')
        if errors:invalid.append([p['id'],errors])
        if p.get('flight'):q['speed']=estimate(**p['flight'])
        scored.append(dict(p,**q))
    return dict(points=scored,invalid=invalid,**out)


def v5(c,scored,mid):
    rules.check_features(c,scored)
    for obj in [c,*scored]:
        require(obj.get('status','confirmed')=='confirmed' and obj.get('confirmed',True) is True
                and obj.get('importable',True) is True
                and not any(obj.get(k) for k in ('unresolved','invalid','conflicts','errors','hold','holds','draft')),
                '暫定または未解決の判定は確定できません')
    require(c.get('started'),'開始日時を確認してください')
    start=datetime.fromisoformat(c['started'])
    end=start+timedelta(seconds=scored[-1]['end'])
    params=inputs(c,scored)
    names=params['names']
    players=list(names.values())
    ids=list(names)
    participants=[dict(player_id=k,player_name=players[i],
                       handedness=c['participants'][i].get('handedness') if len(ids)>2 else None,
                       person_id=None,slot_order=i) for i,k in enumerate(ids)]
    points=[dict(pt=p['id'],server=p['server'],receiver=p['receiver'] if len(ids)>2 else IDS[1-IDS.index(p['server'])],
                 service=p['service'],rally=p['rally'],scorer='s' if p['winner']==p['server'] else 'r',
                 score_type=p['result'],dp=p['dp'],**{k:p.get(k,'') for k in ('win_shot_type','error_type','ue_reason','course')})
            for p in scored]
    m=dict(id=mid,p1_id=ids[0],p2_id=ids[1],p1_name=players[0],p2_name=players[1],**params['rules'],
           retirement_winner_id=c.get('retirement_winner_id'),first_server_id=params['first'],
           p1_person_id=None,p2_person_id=None,imported_read_only=False,participants=participants,
           imported_by_name=None,shared_source_key=None,shared_match_id=None,youtube_video_id=None,
           started_at=start.isoformat(timespec='milliseconds'),completed_at=end.isoformat(timespec='milliseconds'),
           points=points,champion_events=c.get('champion_events',[]),pointCount=len(points),
           gameTransitions=c.get('gameTransitions',[]),contactNotes=c.get('contactNotes',[]),
           revision=c.get('revision',1),manualEndConfirmed=c.get('manualEndConfirmed',False),
           endConfirmed=c.get('endConfirmed',False))
    return dict(version=5,exported_at=datetime.now().isoformat(),scope_fingerprint='guest',
                is_guest=True,persons=[],matches=[m],status='confirmed',importable=True,conflicts=[])


ORDER_FORMAT = 'point-sequence-1'


def source_ids(base, patch):
    """Positive IDs address the immutable snapshot. Insertions carry only editable fields."""
    if 'sequence' not in patch and 'format' not in patch:
        return list(range(1, len(base['points'])+1))
    order = patch.get('sequence')
    require(patch.get('format') == ORDER_FORMAT and isinstance(order, list) and order,
            'ポイントの並びまたは版を確認してください')
    cfg = base['config']
    require(not cfg.get('gameTransitions') and not cfg.get('contactNotes') and
            all(e['event_type']=='sessionEnded' for e in cfg.get('champion_events',[])),
            '特別な進行記録を含むため、点数の変更はメモでお知らせください')
    fields = EDIT | ({'receiver'} if cfg.get('mode')=='champion' else set())
    ids = []
    last = 0
    for item in order:
        if type(item) is int:
            require(last < item <= len(base['points']), '元のポイント番号が重複または順不同です')
            last = item
            ids.append(item)
        else:
            require(isinstance(item,dict) and set(item)==fields,'追加したポイントの項目を確認してください')
            ids.append(None)
    return ids


def aligned(base, ids):
    return [base['points'][i-1] if i is not None else None for i in ids]


def change_summary(base, patch):
    ids = source_ids(base, patch)
    positions = {old:i for i,old in enumerate(ids,1) if old is not None}
    return dict(changed=[positions[p['id']] for p in patch['patches']],
                added=[i for i,old in enumerate(ids,1) if old is None],
                deletedOriginal=[p['id'] for p in base['points'] if p['id'] not in positions])


PATCH_FIELDS = {'source','started','selected','patches','invalid','format','sequence','delivery'}
DRAFT_FIELDS = (PATCH_FIELDS - {'delivery'}) | {'draft','checked','holds'}


def apply(base,patch):
    require(patch.get('source')==base['source'] and patch.get('invalid')==[] and
            isinstance(patch.get('patches'),list),'別試合・別版、形式不正、または未解決の矛盾')
    require(set(patch)<=PATCH_FIELDS,'下書き・保留・未対応の回答は提出に使えません')
    if 'delivery' in patch:
        names = roster(dict(base['config'],match_format=settings(base['config'])['match_format']))
        require(patch['delivery'] in ['none','observer',*[f'self:{i+1}' for i in range(len(names))]],
                '取り込みの立場を確認してください')
    ids=source_ids(base,patch)
    remaining={i for i in ids if i is not None}
    rows=[p.copy() for p in base['points']]
    seen=set()
    for change in patch['patches']:
        require(isinstance(change,dict) and set(change)=={'id','changes'},'修正形式を確認してください')
        n=change['id']; fields=change['changes']
        require(type(n) is int and n in remaining and n not in seen and
                isinstance(fields,dict) and set(fields)<=(EDIT|({'receiver'} if base['config'].get('mode')=='champion' else set())),'修正ID・項目を確認してください')
        seen.add(n)
        row=rows[n-1]
        # Do not attribute a stale reading to a different serve, rally or time interval.
        if any(row.get(k)!=fields[k] for k in fields.keys() & {'server','service','rally','start','end','stop','result','winner'}):
            for key in ('flight','speed','measurements','bounces','track'):
                row.pop(key,None)
        row.update(fields)
    cfg=base['config'].copy()
    if 'sequence' in patch:
        rows=[dict(rows[old-1] if old is not None else patch['sequence'][i],id=i+1)
              for i,old in enumerate(ids)]
        if cfg.get('champion_events'):
            cfg['champion_events']=[dict(e,after_point=len(rows)) for e in cfg['champion_events']]
    if 'started' in patch:cfg['started']=patch['started']
    validate(cfg,rows,base['duration'])
    for old,row in zip(ids,rows):
        if old is None:
            require(row['stop']-row['start']>=1/24,'追加する区間は確認動画の1コマ以上必要です')
    return cfg,rows


def table(path,rows):
    keys='id set game point start end stop server receiver winner gamesBefore before after gamesAfter dp service rally result win_shot_type course error_type ue_reason note memo'.split()
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(keys)
        for p in rows:
            values=[p.get(k,'') for k in keys]
            w.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in values])


ASSETS = HOME/'assets'


def picture(path):
    return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')


def styles():
    return '\n'.join((ASSETS/name).read_text(encoding='utf-8')
                     for name in ('design-tokens.css', 'workspace.css'))


def logo():
    return picture(HOME.parent/'playnsight-edit/assets/logo_appbar.png')


def review_page(payload):
    images = dict(icon='app-icon', swing='momentum', clutch='deciding',
                  board='dashboard', ios='qr-app-store', android='qr-google-play')
    media = {key:picture(ASSETS/(name+'.png')) for key,name in images.items()}
    media['logo'] = logo()
    template = (ASSETS/'review.html').read_text(encoding='utf-8')
    return (template.replace('/*STYLES*/', styles())
            .replace('/*REPLAY*/', (rules.HERE/'replay.js').read_text(encoding='utf-8'))
            .replace('/*ORDER*/', (ASSETS/'point-order.js').read_text(encoding='utf-8'))
            .replace('/*SHOWCASE*/', (ASSETS/'showcase.js').read_text(encoding='utf-8'))
            .replace('/*MEDIA*/', json.dumps(media))
            .replace('/*DATA*/', payload))


def review(root,meta):
    c=read(root/'work/match.json'); rows=read(root/'work/points.json')
    mode=c.get('measurementMode','all')
    require(mode in ('all','score'),'計測設定を確認してください')
    if mode=='score':
        for p in rows:
            for k in ('flight','speed','bounces','track','measurements'):
                p.pop(k,None)
    validate(c,rows,meta['duration'])
    measure=mode=='all' and settings(c)['match_format']=='singles2'
    if measure:
        from measure_court import enable_tracking
        enable_tracking(root,rows)
    if any(p.get('bounces') or p.get('track') for p in rows):
        require(settings(c)['match_format']=='singles2','コート計測はシングルス用です')
        from measure_court import collect
        collect(root,rows)
        validate(c,rows,meta['duration'])
    for row in rows:
        for k in ['memo','win_shot_type','error_type','course','ue_reason']:row.setdefault(k,'')
    results=replay(c,rows)
    identity=digest([meta['size'],meta['sampleHash'],meta['duration']])[:24]
    base=dict(matchId='video-'+identity,config=c,duration=meta['duration'],points=rows)
    key=base['source']=digest(base)[:24]
    folder=root/'確認用'
    require((folder/'proxy.mp4').is_file(),'先にscanしてください')
    snapshot=root/'work'/('review-'+key+'.json')
    if not snapshot.exists():write(snapshot,base)
    require(read(snapshot)==base,'初回版を確認してください')
    payload=json.dumps(dict(base,legend=LEGEND,**inputs(c,rows)),ensure_ascii=False).replace('<',r'\u003c')
    text=review_page(payload)
    # Prepare every file first. The server checks the page against the
    # edition ID in analysis.json, which is published last.
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage=Path(tmp)
        write(stage/'analysis.json',dict(base,**results,status='provisional'))
        table(stage/'points.csv',results['points'])
        (stage/'review-v2.html').write_text(text,encoding='utf-8')
        for name in ('points.csv','review-v2.html','analysis.json'):
            (stage/name).replace(folder/name)
    if measure:
        values=[point_values(p) for p in results['points']]
        print('計測ポイント数',len(values),'点中',
              'サーブ初速',sum('speedKmh' in m for m in values),
              '着弾',sum('landings' in m for m in values),
              '移動距離',sum('distanceM' in m for m in values))
    print(key,results['sets'],results['totals'],'invalid',results['invalid'])


def checked_review(root,meta,patch):
    key=patch['source']
    require(isinstance(key,str) and re.fullmatch('[a-f0-9]{24}',key),'修正元の識別子が不正です')
    snapshot=root/'work'/('review-'+key+'.json')
    require(snapshot.is_file(),'この試合の確認版が見つかりません')
    base=read(snapshot)
    require(key==digest({k:v for k,v in base.items() if k!='source'})[:24]
            and base['matchId']=='video-'+digest([meta['size'],meta['sampleHash'],meta['duration']])[:24]
            and read(root/'確認用/analysis.json')['source']==key,'映像または確認版が違います')
    cfg,rows=apply(base,patch)
    result=replay(cfg,rows)
    require(not result['invalid'],f"矛盾があります {result['invalid']}")
    return base,cfg,rows,result


def receipt_name(receipt):
    require(re.fullmatch(r'PS-[0-9a-f]{24}',receipt),'確認画面から依頼文をもう一度コピーしてください')
    return 'Playnsight-'+receipt+'.json'


def read_receipt(folder,receipt):
    """Read a specific regular file once, verifying its bytes at both stages."""
    name=receipt_name(receipt)
    missing='指定の修正ファイルがありません。保存先と番号を確認してください。'
    try:
        from local_io import open_receipt
        fd=open_receipt(folder/name)
        with os.fdopen(fd,'rb') as stream:
            require(stat.S_ISREG(os.fstat(fd).st_mode),'通常の修正ファイルを選んでください')
            raw=stream.read(4*1024*1024+1)
    except OSError as e:
        raise ValueError(missing) from e
    require(len(raw)<=4*1024*1024 and hashlib.sha256(raw).hexdigest()[:24]==receipt[3:],
            '保存した内容と依頼文が一致しません。確認画面からやり直してください')
    patch=json.loads(raw)
    required={'source','started','selected','patches','invalid'}
    if isinstance(patch,dict) and 'sequence' in patch:
        required.update(('format','sequence'))
    require(isinstance(patch,dict) and set(patch) in (required,required|{'delivery'})
            and isinstance(patch['started'],str) and isinstance(patch['patches'],list)
            and all(isinstance(item,dict) and set(item)=={'id','changes'} for item in patch['patches']),
            'ポイント修正の形式が違います')
    return raw,patch


def receive(root,meta,receipt):
    """Resolve exactly one explicitly requested download. Never pick by recency."""
    require(not (root/'確定版').exists(),'確定版が既にあります。再提出の内容を確認してください')
    filename=receipt_name(receipt)
    raw,patch=read_receipt(Path.home()/'Downloads',receipt)
    base,cfg,rows,result=checked_review(root,meta,patch)
    work=root/'work'
    require(work.resolve()==work,'試合の作業場所を確認してください')
    target=work/filename
    try:
        with target.open('xb') as out:
            out.write(raw)
    except FileExistsError:
        require(not target.is_symlink() and target.is_file() and target.read_bytes()==raw,
                '受取済みの内容と一致しません')
    return dict(patch='work/'+filename,source=base['source'],**change_summary(base,patch),
                memo=[row['id'] for row in rows if row.get('memo')],started=cfg.get('started'),
                delivery=patch.get('delivery'),
                sets=result['sets'],totals=result['totals'])


def finalize(root,meta,patch,qr=False,options=None):
    base,cfg,rows,result=checked_review(root,meta,patch)
    key=base['source']
    if qr and 'delivery' in patch:
        role='observer' if options and options.observer else f'self:{options.self_slot if options else None}'
        require(role==patch['delivery'],'提出時の取り込み指定と違います。立場と番号を確認してください')
    require(cfg.get('started'),'開始日時を確認してください')
    output=v5(cfg,result['points'],base['matchId'])
    if cfg.get('gameTransitions') or cfg.get('contactNotes'):
        from prepare import prepare
        prepare(output,None,'dev')
    ids=source_ids(base,patch)
    original=aligned(base,ids)
    stats={}
    for k in ['winner','service','rally','result','win_shot_type','error_type','course','ue_reason']:
        pairs=[(a[k],b[k]) for a,b in zip(original,rows) if a is not None and
               (k in ('winner','service','rally','result') or
               (a[k] and b[k] and a['rally']==b['rally'] and a['winner']==b['winner'] and
                a['server']==b['server'] and a['result']==b['result']))]
        stats[k]=[sum(x==y for x,y in pairs),len(pairs)]
        if k=='rally':stats['rallyWithinOne']=[sum(abs(x-y)<=1 for x,y in pairs),len(pairs)]
    report=dict(source=key,matchId=base['matchId'],config=cfg,status='confirmed',comparison=stats,**result)
    if 'sequence' in patch:report['originalIds']=ids
    dest=root/'確定版'
    require(not dest.exists(),'確定版が既にあります。再実行による上書きを停止しました')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder=Path(tmp)/'final';folder.mkdir()
        write(folder/'playnsight-v5.json',output)
        write(folder/'analysis.json',report)
        write(folder/'corrections.json',patch)
        table(folder/'points.csv',result['points'])
        publish(folder,base,report)
        folder.rename(dest)
    # Confirmation and delivery have separate lifetimes. A blocked QR can be
    # retried with the same confirmed data, without applying corrections twice.
    if qr:
        make_qr(dest,options)
    print(result['sets'],result['totals'],stats)


def esc_rules(r):
    return html.escape(' · '.join(f'{k}={v}' for k,v in r.items()))


def publish(folder,base,report):
    esc=html.escape
    c=report['config']
    names=inputs(c,report['points'])['names']
    labels=dict(winner='得点者',server='サーバー',service='サーブ',rally='打数',result='決まり方',
                win_shot_type='得点側の球種',error_type='失点側の球種',course='コース',
                ue_reason='方向',start='開始',end='決着',stop='終了',memo='メモ',rallyWithinOne='打数 ±1')
    if len(names)>2:labels['receiver']='チャンピオン'
    def show(k,v):
        return esc(str((names if k in ('server','winner','receiver') else LEGEND.get(k,{})).get(v,v) or ('0' if v==0 else '—')))
    rows=[];changes=[]
    speeds=[dict(id=p['id'],server=p['server'],**p['speed']) for p in report['points'] if p.get('speed')]
    if speeds:
        with (folder/'serve-speed.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=speeds[0].keys())
            writer.writeheader()
            writer.writerows(speeds)
    ids=report.get('originalIds',list(range(1,len(base['points'])+1)))
    kept=set(ids)
    for p in base['points']:
        if p['id'] not in kept:
            changes.append(['元'+str(p['id']),'削除',p['start'],''])
    for a,b in zip(aligned(base,ids),report['points']):
        i=b['id']
        if a is None:
            changes.append([i,'追加','',b['start']])
        else:
            for k in labels:
                if (k in EDIT or k=='receiver') and a[k]!=b[k]:changes.append([i,labels[k],a[k],b[k]])
        cells=[str(i),f'<a href="../確認用/proxy.mp4#t={b["start"]:.3f},{b["stop"]:.3f}">{int(b["start"]//60)}:{int(b["start"]%60):02}</a>',
               f'{b["set"]} / {b["game"]}',show('server',b['server'])+' '+str(b['service'])+(' → '+show('receiver',b['receiver']) if len(names)>2 else ''),
               str(b['speed']['estimatedInitialKmh']) if b.get('speed') else '—',show('winner',b['winner']),b['before']+' → '+b['after']+(' ★' if b['dp'] else ''),
               '-'.join(map(str,b['gamesAfter'])),*[show(k,b[k]) for k in ['rally','result','win_shot_type','course','error_type','ue_reason','memo']]]
        rows.append('<tr>'+''.join('<td>'+s+'</td>' for s in cells)+'</tr>')
    with (folder/'changes.csv').open('w',encoding='utf-8-sig',newline='') as f:
        csv.writer(f).writerows([['No.','項目','初回','確定']]+[["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in row] for row in changes])
    stats='　'.join(f'{labels[k]} {n}/{total} ({n/total:.1%})' for k,(n,total) in report['comparison'].items() if total)
    summary='　'.join('–'.join(map(str,x)) for x in report['sets'] or [report['totals']])
    header=''.join('<th>'+x+'</th>' for x in 'No. 動画 S/G サーブ 推定km/h 得点者 ポイント ゲーム 打数 決まり方 得点側 コース 失点側 方向 メモ'.split())
    (folder/'index.html').write_text(f"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Playnsight｜試合レポート</title><style>body{{margin:3%;font:15px system-ui;color:#163d46;background:#f4f7f6}}p{{line-height:1.8}}b,a{{color:#006a58}}div{{overflow:auto;max-height:65vh}}table{{border-spacing:0;background:white;min-width:100%}}th,td{{white-space:nowrap;text-align:left;padding:9px;font-size:13px;border-bottom:1px solid #e2edeb}}th{{position:sticky;top:0;color:white;background:#143a43}}td:last-child{{white-space:normal;min-width:160px;overflow-wrap:anywhere}}</style>
<b>PLAYNSIGHT　 / 　{esc(c['started'])}</b><h1>{esc(' × '.join(names.values()))}　{summary}</h1>
<p>{esc_rules(settings(c))}</p><p>{len(rows)}ポイント　{'–'.join(map(str,report['totals']))}　{settings(c)['end_reason']}　★ 決定点　<a href="points.csv">全ポイント</a>　<a href="changes.csv">修正差分</a></p>
<div><table><thead><tr>{header}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<h3>初回判定と確認後の一致</h3><p>{stats}</p><p>未修正欄を正しいと仮定した比較です。球種・コース・方向は同じ決まり方、得点者、サーバー、打数で両方に値がある点のみ。ポイントの検出漏れは評価していません。</p>
<p>判定材料　{esc(c['evidence'])}</p></html>""",encoding='utf-8')


def registration_page(path,info,delivery,slot):
    esc=html.escape
    title=esc(' × '.join(info['players']))
    started=esc((info.get('started') or '日時不明').replace('T',' ').removesuffix('.000'))
    score='　'.join('–'.join(map(str,x)) for x in info['sets'] or [info['totals']])
    role=f"選手{slot}　{esc(info['self'])}" if slot else "記録者（出場なし）"
    env="開発版専用" if info['environment']=='dev' else "通常版・TestFlight用"
    if info['transport']=='file':
        intro = ('得点と計測値を1ファイルにまとめました。スマホに送ってください。'
                 if info['fileVersion']==2 else '試合全体を1ファイルに保存しました。端末に送ってください。')
        action=(f'<p>{intro}</p>'
                '<a class="download" href="match.playnsight" download>match.playnsight を保存</a>'
                '<p>アプリの設定で「解析した試合のファイルを開く」から選びます。バックアップ復元には使用しません。</p>')
    else:
        link=esc((path/'match.txt').read_text().strip())
        action=(f'<img class="matchQR" src="{picture(path/"match.png")}" alt="この試合の登録用QR">'
                '<p>スマホのカメラでQRを読み取ります。</p>'
                '<details><summary>QRを読み取れないとき</summary>'
                '<p>リンクをコピーして、対応版の設定で「解析した試合のリンクを貼り付ける」を選びます。</p>'
                f'<textarea readonly aria-label="リンク本文" id="link">{link}</textarea>'
                '<button id="copyLink">リンク本文をコピー</button> <a href="match.txt">リンク本文を開く</a>'
                '<small id="result" role="status"></small></details>'
                '<script>document.getElementById("copyLink").onclick=async()=>{'
                'const l=document.getElementById("link"),r=document.getElementById("result");'
                'try{await navigator.clipboard.writeText(l.value);r.textContent="コピーしました"}'
                'catch{l.focus();l.select();r.textContent="選択されたリンクをコピーしてください"}}</script>')
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Playnsight｜試合の取り込み</title><style>{styles()}</style>
<body data-pn="workspace"><main class="registration stack">
<div class="appBrand"><img src="{logo()}" alt="Playnsight"></div>
<section class="card stack">
<div class="line split"><h1>試合を取り込む</h1><span class="badge">登録用データ</span></div>
<div class="record"><strong>{title}</strong><b>{score}</b>
<span>{started}　{info['points']}ポイント</span><span>{role}　／　{env}・{esc(delivery)}</span></div>
<p>Playnsightにログインし、非公開クラウド同期をオンにしてください。</p>
{action}
<p class="code">照合コード　{esc(info['check'])}</p>
<p>登録先と参加者を選び、相手・スコア・照合コードが一致したら、アプリで「非公開で登録する」を押してください。</p>
<small>作成しただけでは登録されません。登録状況はアプリで確認してください。このデータには選手名と試合記録が含まれます。公開しないでください。</small>
<details><summary>試合設定</summary>{esc_rules(info['rules'])}</details>
</section></main></body></html>"""


def confirmed_data(folder):
    path=folder/'playnsight-v5.json'
    require(not path.is_symlink() and path.stat().st_size<=8000000,'確定版ファイルを確認してください')
    data=read(path)
    report=folder/'analysis.json'
    if report.exists():
        require(not report.is_symlink(),'確定版の保存先を確認してください')
        detail=read(report)
        rules.check_features(detail)
        require(detail['status']=='confirmed' and not detail.get('invalid') and
                data['matches']==v5(detail['config'],detail['points'],detail['matchId'])['matches'],
                '確定した試合と登録用データが一致しません')
    return data


def issue(folder,data,slot,env,target_version=None,target_file_version=None,scores_only=False):
    from prepare import prepare, write_payload
    out=folder/'登録用'
    require(not out.exists() and not out.is_symlink(),'登録用ファイルが既にあります')
    report=folder/'analysis.json'
    rows=[] if scores_only or not report.exists() else observations(data,read(report))
    if rows:
        payload,info=measured_file(data,rows,slot,env,target_file_version)
    else:
        require(target_file_version!=2,'計測値がありません。通常の取り込みを使ってください')
        payload,info=prepare(data,slot,env,target_version=target_version,target_file_version=target_file_version)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path=Path(temp)/'qr';path.mkdir()
        write_payload(payload,info,path/'match.png',path/'match.txt')
        delivery=('.playnsight v'+str(info['fileVersion'])) if info['transport']=='file' else ('QR '+info['version'])
        page=registration_page(path,info,delivery,slot)
        (path/'index.html').write_text(page,encoding='utf-8')
        path.rename(out)
    return info


def make_qr(folder,options=None):
    from prepare import SupportRequired
    require(options and (options.observer or options.self_slot),'--observer または --self で本人の位置を指定してください')
    try:
        info=issue(folder,confirmed_data(folder),options.self_slot,options.env,
                   options.target_version,options.target_file_version,getattr(options,'scores_only',False))
    except SupportRequired as error:
        # Only a normal, completed browser submission can open a capability prompt.
        if (getattr(options,'submitted',None) and options.open and options.env=='prod'
                and not getattr(options,'scores_only',False) and (error.transport!='qr' or options.target_version is None)):
            info=dict(status='awaiting_support',transport=error.transport,registered=False,
                      issued=False,confirmed=True,message=str(error))
        else:
            raise SystemExit(f'確定版は保存済みです。登録用データは未発行です。{error} 確認後に qr で再開できます。')
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,OSError,ImportError,subprocess.SubprocessError) as error:
        reason='画像の生成を確認してください。' if isinstance(error,subprocess.SubprocessError) else str(error)
        raise SystemExit(f'確定版は保存済みです。登録用データの作成を中止しました。{reason}')
    print(json.dumps(info,ensure_ascii=False))


class PendingRegistration:
    """Bind a compatibility check to one confirmed submission and its original role."""
    def __init__(self, folder):
        from prepare import prepare, SupportRequired
        self.folder=folder
        data,patch,report=self.snapshot()
        role=patch.get('delivery')
        require(isinstance(role,str) and re.fullmatch(r'observer|self:[1-5]',role),
                '確認時の取り込み方法を確認してください')
        self.slot=None if role=='observer' else int(role[-1])
        require(report['status']=='confirmed' and report['source']==patch['source'],
                '確定した試合と取り込み方法を確認してください')
        self.key=digest([data,patch,report])
        rows=observations(data,report)
        try:
            prepare(data,self.slot,'prod')
        except SupportRequired as error:
            basic=error.transport
        else:
            basic='standard'
        self.fallback=None
        if rows:
            measured_file(data,rows,self.slot,'dev',2)
            self.transport='measured'
            self.fallback=basic
        else:
            require(basic!='standard','対応確認は不要です。確定版から登録用データを作成してください')
            self.transport=basic
        self.html=support_page(report,data['matches'][0]['participants'],self.slot,self.transport,self.fallback).encode()

    def snapshot(self):
        return (confirmed_data(self.folder),read(self.folder/'corrections.json'),read(self.folder/'analysis.json'))

    def confirm(self,request):
        basic=self.fallback is not None and request=={'confirmed':'basic-'+self.fallback}
        require(basic or request=={'confirmed':self.transport},'確認する形式が異なります')
        snapshot=self.snapshot()
        require(digest(snapshot)==self.key,'確定版が変更されています')
        # The browser cannot select a role, path, environment or other capability.
        kind=self.fallback if basic else self.transport
        options={'measured':{'target_file_version':2},'qr':{'target_version':4},
                 'file':{'target_file_version':1},'standard':{}}[kind]
        issue(self.folder,snapshot[0],self.slot,'prod',scores_only=basic,**options)


def support_page(report,participants,slot,transport,fallback=None):
    names=[player['player_name'] for player in participants]
    title=html.escape(' × '.join(names))
    role=f'選手{slot}　{html.escape(names[slot-1])}' if slot else '記録者（出場なし）'
    score=html.escape('　'.join('–'.join(map(str,x)) for x in report['sets'] or [report['totals']]))
    alternative=''
    if transport=='measured':
        items=[point_values(p) for p in report['points']]
        labels=[label for key,label in [('speedKmh','サーブ初速'),('landings','着弾分布'),('distanceM','移動距離'),
                                         ('serveCourse','サーブコース'),('firstFault','1stフォルト'),('secondFault','2ndフォルト')]
                if any(key in row for row in items)]
        hint=('「解析した試合のファイルを開く」に <strong>.playnsight v1–v2</strong> と表示されていれば、'
              '得点と一緒に'+'・'.join(labels)+'を取り込めます。')
        action='表示を確認して計測値入りファイルを作る'
        help_text,label={
            'standard':('従来のQRで試合記録を取り込めます。','計測値なしでQRを作る'),
            'qr':('「解析した試合のリンクを貼り付ける」に QR v1–v4 と表示される場合に使えます。','QR v1–v4を確認してQRを作る'),
            'file':('「解析した試合のファイルを開く」に .playnsight v1 と表示される場合に使えます。','v1を確認してファイルを作る')
        }[fallback]
        alternative=f'''<details><summary>計測値を含めずに取り込む</summary>
<p>{help_text} 登録済みの試合にあとから計測値は追加されません。</p>
<button id="basic" data-format="basic-{fallback}">{label}</button></details>'''
    elif transport=='qr':
        hint='「解析した試合のリンクを貼り付ける」の下に <strong>QR v1–v4</strong> と表示されていますか？'
        action='表示を確認してQRを作る'
    else:
        hint='この試合はファイルで取り込みます。<strong>「解析した試合のファイルを開く」</strong> と表示されていますか？'
        action='表示を確認してファイルを作る'
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Playnsight｜取り込みの準備</title><style>{styles()}</style>
<body data-pn="workspace"><main class="registration stack">
<div class="appBrand"><img src="{logo()}" alt="Playnsight"></div>
<section class="card stack">
<div class="line split"><h1>取り込みの準備</h1><span class="badge">試合は確定済み</span></div>
<div class="record"><strong>{title}</strong><b>{score}</b><span>{len(report['points'])}ポイント　／　{role}</span></div>
<p>スマホでPlaynsightの「設定」を開いてください。</p>
<p>{hint}</p>
<button class="main" id="confirmSupport" data-format="{transport}">{action}</button>
{alternative}
<p id="result" role="status" hidden></p>
<small>表示がなければ、この画面を閉じてかまいません。試合はこのパソコンに保存済みです。アプリの更新後に、同じ会話で「取り込み画面をもう一度開いて」と伝えてください。</small>
<small>アプリへの登録は次の画面で案内します。</small>
</section></main>
<script>
const buttons=document.querySelectorAll('button[data-format]'), result=document.getElementById('result');
for(const button of buttons) button.onclick=async()=>{{
 buttons.forEach(b=>b.disabled=true);result.hidden=false;result.textContent='登録用データを作成しています…';
 try{{
  const response=await fetch('confirm-support',{{method:'POST',headers:{{'Content-Type':'application/json'}},
   body:JSON.stringify({{confirmed:button.dataset.format}})}});
  if(!response.ok)throw Error();
  location.reload();
 }}catch{{
  result.textContent='作成を確認できませんでした。試合は保存済みです。Codexに「取り込み画面をもう一度開いて」と伝えてください。';
  buttons.forEach(b=>b.disabled=false);
 }}
}};
</script></body></html>"""


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('root',type=Path)
    sub=cli.add_subparsers(dest='cmd',required=True)
    from review_server import Edition, launch
    sub.add_parser('review').add_argument('--open',action='store_true')
    sub.add_parser('open')
    sub.add_parser('registration')
    sub.add_parser('submitted').add_argument('edition')
    sub.add_parser('receive').add_argument('receipt')
    p=sub.add_parser('finish')
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument('--patch',type=Path)
    source.add_argument('--receipt')
    source.add_argument('--submitted',metavar='EDITION')
    p.add_argument('--qr',action='store_true')
    for parser in (p,sub.add_parser('qr')):
        parser.add_argument('--open',action='store_true')
        role=parser.add_mutually_exclusive_group()
        role.add_argument('--observer',action='store_true')
        role.add_argument('--self',dest='self_slot',type=int,choices=range(1,6))
        parser.add_argument('--env',choices=['dev','prod'],default='prod')
        parser.add_argument('--target-version',type=int,choices=range(1,rules.SPEC['version']+1),
                            help='Maximum QR version verified in the receiving app settings')
        parser.add_argument('--target-file-version',type=int,choices=[rules.SPEC['fileVersion'],2])
        parser.add_argument('--scores-only',action='store_true',help='Omit measurements only when explicitly requested')
    args=cli.parse_args()
    root=args.root.resolve()
    try:
        if args.cmd=='registration':
            launch(root,registration=True)
        elif args.cmd=='qr':
            make_qr(root/'確定版',args)
            if args.open:launch(root,registration=True)
        else:
            meta=check(root)
            if args.cmd=='review':
                review(root,meta)
                if args.open:launch(root)
            elif args.cmd=='open':
                launch(root)
            elif args.cmd=='receive':
                print(json.dumps(receive(root,meta,args.receipt),ensure_ascii=False))
            elif args.cmd=='submitted':
                _,summary=Edition(root,args.edition).submitted(meta)
                print(json.dumps(summary,ensure_ascii=False))
            else:
                if args.submitted:
                    require(not (args.qr or args.observer or args.self_slot),'取り込み方法は完了画面の選択を使います')
                    patch,_=Edition(root,args.submitted).submitted(meta)
                    role=patch['delivery']
                    args.observer=role=='observer'
                    args.self_slot=int(role.split(':')[1]) if role.startswith('self:') else None
                    args.qr=role!='none'
                else:
                    patch=read_receipt(root/'work',args.receipt)[1] if args.receipt else read(args.patch)
                finalize(root,meta,patch,args.qr,args)
                if args.qr and args.open:launch(root,registration=True)
    except (ValueError,KeyError,OSError,TypeError,IndexError,subprocess.SubprocessError) as error:
        sys.exit(f'処理を中止しました。{error}')
