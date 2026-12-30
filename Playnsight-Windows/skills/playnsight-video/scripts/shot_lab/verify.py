"""Freeze independent predictions, apply v2 answers and plot rally movement."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import numpy as np
from attributes import FIELDS, check, unpack
from lab import read,save,HOME
from movement import estimate,zone


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,allow_nan=False).encode()).hexdigest()


def freeze(readings,folder,*,replay=False):
    raw=read(readings)
    if raw['version']!=2 or not raw['source']:
        raise ValueError('版とsourceを確認してください')
    data=[]
    fields='id player match point shot time game set side outcome predicted'.split()
    for r in raw['shots']:
        if not replay and (r['origin']!='prediction' or r.get('review') or r['attributes']!=r['predicted']):
            raise ValueError('確認前の推定だけを使用してください')
        check(r['predicted'],r['shot']==1)
        data.append({k:r[k] for k in fields})
    if not data or len({s['id']for s in data})!=len(data) or len({s['match']for s in data})!=1:
        raise ValueError('試合または打球IDを確認してください')
    if any(a['time']>=b['time'] for a,b in zip(data,data[1:])):
        raise ValueError('打点順を確認してください')
    for i,r in enumerate(data):
        if r['id']!=f"{r['point']}-{r['shot']}" or r['side'] not in ('near','far'):
            raise ValueError('打球IDまたは撮影側を確認してください')
        if r['shot']>1 and (not i or data[i-1]['point']!=r['point'] or data[i-1]['shot']+1!=r['shot']):
            raise ValueError('打球が欠落しています')
    group={}
    for r in sorted(data,key=lambda a:digest([raw['source'],a['id']])):
        if r['shot']>1:
            group.setdefault(r['point'],r['id'])
    blind=list(group.values())[:24]
    obj=dict(names=raw.get("players",{}),source=raw['source'],shots=data,replay=replay,blind=blind)
    folder.mkdir(exist_ok=True,parents=True)
    with (folder/'frozen.json').open('x') as out:
        json.dump(dict(data=obj,checksum=digest(obj)),out,ensure_ascii=False,allow_nan=False)
    save(folder/'focus.json',dict(source=raw['source'],ids=blind))
    return obj


def metrics(rows):
    out={}
    for field in ('hand','stroke','kind','bounce','both'):
        keys=['hand','stroke'] if field=='both' else [field]
        known=[r for r in rows if r['shot']>1 and r['origin']=='review' and
               all(r['attributes'][k] is not None for k in keys)]
        available=[r for r in known if all(r['predicted'][k] is not None for k in keys)]
        out[field]=[sum(all(r['attributes'][k]==r['predicted'][k] for k in keys)
                        for r in available),len(available),len(known)]
    return out


def label(a):
    def name(f):return FIELDS[f][1].get(a[f],'')
    if a['stroke']=='serve':return 'サーブ'
    if a['stroke']=='smash':return 'スマッシュ'
    return name('hand')+(name('stroke') or '打ち方不明')


def evaluate(folder,patch,dest,tracks=None):
    frozen=read(folder/'frozen.json')
    obj=frozen['data']
    if digest(obj)!=frozen['checksum']:
        raise ValueError('予測ファイルが変わっています')
    rows=obj['shots']
    details=unpack(read(patch) if patch else None,obj['source'],rows)
    for r in rows:
        k=r['id']
        r['attributes']=details.get(k,r['predicted'])
        r['origin']='review' if k in details else 'prediction'
        r['position']=details.get(k,{}).get('position')
        r['zone']=zone(r['position'])
        r['label']=label(r['attributes'])
        r['ue']=int(r['outcome']=='u' and r['shot']>1)
    for a,b in zip(rows,rows[1:]):
        if a['point']==b['point']:
            a['reply']=b['id']
            a['elapsed']=round(b['time']-a['time'],3)
    movement=[]
    if tracks:
        tr=read(tracks)
        if tr.get('source')!=obj['source'] or tr.get('hz')!=6:
            raise ValueError('追跡ファイルの試合・時刻を確認してください')
        movement=estimate(rows,tr['tracks'])
    result=dict(source=obj['source'],replay=obj['replay'],total=len(rows),count=len(details),
                all=metrics(rows),sample=metrics([r for r in rows if r['id'] in obj['blind']]),
                players={},offsets={})
    for p in sorted({r['player']for r in rows}):
        totals=[m for m in movement if m['player']==p]
        used=sum(m['used']for m in totals)
        times=sum(m['ticks']for m in totals)
        replies=[r for r in rows if r['player']==p and r['shot']>1 and 'reply' in r]
        observed=[r['otherMeters']for r in replies if 'otherMeters' in r]
        result['players'][p]=dict(ticks=times,used=used,
            meters=[round(sum(t[a]for t in totals),1) for a in ('weak','meters','strong')] if used else None,
            response=[len(observed),len(replies),round(float(np.median(observed)),2)if observed else None])
    for s in ('near','far'):
        seen=[r for r in rows if r['side']==s and r['position'] is not None]
        paired=[r for r in seen if 'offset' in r]
        result['offsets'][s]=dict(positions=len(seen),paired=len(paired),
          median=round(float(np.median([r['offset']for r in paired])),2)if paired else None,
          zoneMatch=sum(r['zone']==r['autoZone']for r in paired))
    dest.mkdir(parents=True,exist_ok=False)
    save(dest/'summary.json',result)
    save(dest/'rallies.json',movement)
    save(dest/'answers.json',dict(version=2,source=obj['source'],details=details))
    with (dest/'shots.csv').open('w',encoding='utf-8-sig',newline='')as out:
        w=csv.writer(out)
        w.writerow('打球 選手 セット ゲーム 手前奥 秒 確認済 事前推定 集計球種 種類 バウンド UE 足元X 足元Y 入力位置区分 追跡とのずれm 次打 次打まで秒 相手移動m'.split())
        for r in rows:
            a=r['attributes']
            w.writerow([r['id'],r['player'],r['set'],r['game'],r['side'],r['time'],int(r['origin']=='review'),
              label(r['predicted']),r['label'],*[FIELDS[f][1].get(a[f],'')for f in ('kind','bounce')],r['ue'],
              *(r['position'] or ('','')),r['zone'],r.get('offset'),r.get('reply'),r.get('elapsed'),r.get('otherMeters')])
    payload=json.dumps(dict(names=obj["names"],summary=result,rows=rows,movement=movement),ensure_ascii=False,allow_nan=False).replace('<',r'\u003c')
    (dest/'results.html').write_text((HOME/'results.html').read_text().replace('/*DATA*/',payload))
    print(json.dumps(result,ensure_ascii=False))
    return result


if __name__=='__main__':
    arg=argparse.ArgumentParser()
    sub=arg.add_subparsers(dest='action',required=True)
    f=sub.add_parser('freeze')
    f.add_argument('readings',type=Path)
    f.add_argument('folder',type=Path)
    f.add_argument('--replay',action='store_true')
    e=sub.add_parser('evaluate')
    e.add_argument('folder',type=Path)
    e.add_argument('dest',type=Path)
    e.add_argument('--patch',type=Path)
    e.add_argument('--tracks',type=Path)
    a=arg.parse_args()
    if a.action=='freeze':
        freeze(a.readings,a.folder,replay=a.replay)
    else:
        evaluate(a.folder,a.patch,a.dest,a.tracks)
