"""Local, versioned feedback for Playnsight. No video reads and no training."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

SK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SK),str(SK/'shot_lab')]
import match
from local_io import locked_file
import attributes
import trails

POINT = 'winner server near service rally result win_shot_type course error_type ue_reason start end stop'.split()
HIT = ['type','bounce','time','role']
def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def unique(pairs):
    d=dict(pairs)
    require(len(d)==len(pairs),'JSONキー重複')
    return d

def read(path):
    return json.loads(path.read_text('utf-8-sig'),object_pairs_hook=unique)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def record(kind,i,t,old,new,fields,**extra):
    return dict(kind=kind,id=i,time=t,initial={k:old.get(k) for k in fields},
                answer={k:new[k] for k in fields if k in new and new[k] not in (None,'')},
                **extra)

def diff(old,new,keys):
    return [k for k in keys if k in new and old.get(k)!=new[k]]

def lab(base,a):
    f=read(base); b=f['data']
    require(f['checksum']==hashlib.sha256(json.dumps(b,sort_keys=True,allow_nan=False).encode()).hexdigest()
            and b['replay'] is False,'固定予測が不一致または再現試験')
    ids={s['id']:s for s in b['shots']}
    require(len(ids)==len(b['shots']) and len({s['match'] for s in ids.values()})==1,'打球の重複・試合混在')
    details=attributes.unpack(a,b['source'],b['shots'])
    out=[]
    for i,v in details.items():
        s=ids[i]
        r=record('shot',i,s['time'],s['predicted'],v,attributes.FIELDS,
                 side=s['side'],player=s['player'],point=s['point'],serve=s['shot']==1,
                 group='blind' if i in b['blind'] else 'additional')
        if v['position'] is not None:
            r['positionHint']=dict(xy=v['position'],unit='half-court',quality='diagram-approximate')
        out.append(r)
    return b['shots'][0]['match'],out

def points(base,a):
    b=read(base)
    require(base.name=='review-'+a['source']+'.json' and
            match.digest({k:v for k,v in b.items() if k!='source'})[:24]==a['source'],'確認版が不一致')
    cfg,after=match.apply(b,a)
    require(not match.replay(cfg,after)['invalid'],'採点未解決')
    out=[]
    for x,y in zip(match.aligned(b,match.source_ids(b,a)),after):
        if x is None:continue
        changed=diff(x,y,POINT)
        if changed:
            out.append(record('point',x['id'],x['end'],x,y,changed,changed=changed))
    return b['matchId'],out

def validate_fields(q,players):
    for k,allowed in match.FIELDS.items():
        if k in ('server','winner'):allowed=players
        require(q[k] in allowed or (k not in ('server','winner','service','result') and q[k]==''),k)
    require(type(q['service']) is int and type(q['rally']) is int and 0<=q['rally']<=255,'打数・サービス')

def studio(base,a):
    b=read(base)
    match.rules.check_features(b,a)
    trails.join(b,a)
    shots={s['id']:s for s in b['shots']}
    out=[]
    for x,y in zip(b['points'],a['points']):
        require(type(y['id']) is int and type(y['included']) is bool and type(y['hold']) is bool,'確認状態')
        if not y['included'] or y['hold']:continue
        validate_fields(y,match.IDS)
        require(y['near'] in match.IDS and 0<=y['start']<y['end']<y['stop']<=b['duration'],'位置・時刻')
        changed=diff(x,y,POINT)
        if changed:
            out.append(record('point',x['id'],x['end'],x,y,changed,changed=changed))
        for h in y['hits']:
            s=shots.get(h['id'])
            require(h['role'] in ('live','fault','let','skip') and h['bounce'] in ('','yes','no','immediate')
                    and (not h['type'] or h['type'] in match.SHOTS) and 0<=h['time']<=b['duration'],'打球内容')
            if not s:
                out.append(record('added',h['id'],h['time'],{},h,HIT,point=x['id'],comparable=False))
                continue
            old=dict(time=s['time'],type=s['shotType'],bounce=s['attributes'].get('bounce') or s.get('bounceEstimate') or '',
                     role='let' if s.get('let') else 'live' if s['shot'] else 'fault')
            fields=diff(old,h,HIT)
            if fields:
                out.append(record('hit',h['id'],s['time'],old,h,fields,point=x['id'],changed=fields,
                                  player=s.get('player'),comparable=h['role']!='skip' and
                                  not set(fields).intersection(['time','role']) and
                                  all(y.get(k)==x.get(k) for k in ('server','near','rally'))))
    return b.get('matchId'),out

def observer(base,a):
    m=read(base)
    require(all(a[k]==m[k] for k in ('format','source','revision')),'回答版不一致')
    editions=[p for p in base.parent.parent.glob('総合解析-v*/採点版.json') if sha(p)==m['revision']]
    require(len(editions)==1,'採点版の特定失敗')
    b=read(editions[0]); require(b['source']==a['source'],'採点元不一致')
    groups=a['rounds']
    require(groups[0]==m['first'] and all(type(g)==list and 0<len(g)<=5 for g in groups[1:]),'抽出群')
    ids=sum(groups,[])
    require(len(ids)==len(set(ids)) and all(type(i)==int and 1<=i<=len(b['points']) for i in ids),'抽出ID')
    seen=set(); out=[]
    fields='winner result service rally win_shot_type error_type ue_reason'.split()
    for z in a['answers']:
        i=z['id']; changes=z['changes']
        require(type(i)==int and i in ids and i not in seen,'回答ID')
        seen.add(i);x=b['points'][i-1]
        require(i==x['id'] and x['sourceDecisionFrame']==z['frame'] and isinstance(changes,dict)
                and set(changes)<=set(fields) and set(diff(x,changes,fields))==set(changes)
                and z['state'] in (['edit'] if changes else ['hold','ok']),'回答内容')
        if z['state']=='hold':continue
        y={**x,**changes}
        require(y['winner'] in ('S','O') and y['result'] in match.RESULTS and type(y['service']) is int and y['service'] in (1,2)
                and (y['rally'] is None or type(y['rally']) is int and 0<=y['rally']<=255),'採点内容')
        for k in fields[4:]:
            require(y[k]=='' or y[k] in match.FIELDS[k],k)
        n=y['rally']; result=y['result']; serving=y['winner']==x['server']
        if result=='s':require(serving and n==1 and y['win_shot_type']=='s','エース')
        elif result=='d':require(not serving and n==0 and y['service']==2,'ダブルフォルト')
        elif n is not None:require(n>=2 and ((n%2==1)==serving)==(result in 'wl'),'打順矛盾')
        for k,allowed in [('win_shot_type','wslfp'),('error_type','ufp'),('ue_reason','ud')]:
            require(not y[k] or result in allowed,k)
        out.append(record('point',i,None,x,y,sorted(changes) if changes else fields,
                          decisionFrame=z['frame'],state=z['state']))
    return b['matchId'],out

def feet(base,a):
    """Only explicit feedback, including accepted estimates. Missing entries stay unknown."""
    from court import transform,project
    from verify import digest
    import numpy as np
    b=read(base)
    require(all(a[k]==b[k] for k in ('source','matchId','trial','format')) and
            b['source']==match.digest({k:v for k,v in b.items() if k!='source'})[:24],'足元確認版の不一致')
    run=base.resolve().parent.parent
    trial=(run/b['lab']).resolve()
    require(trial.parent==run and sha(trial/'tracks.json')==b['tracksSHA256'],'足元追跡版の不一致')
    frozen=read(trial/'frozen.json')
    require(frozen['checksum']==digest(frozen['data'])==b['frozen'] and
            frozen['data']['source']==b['trial'],'固定予測の不一致')
    meta=read(run/'work/source.json')
    w,h=b['size']
    require(meta['sampleHash']==b['sampleHash'] and [meta['width'],meta['height']]==[w,h],'原本不一致')
    tr=read(trial/'tracks.json')
    H,_=transform(tr['calibration']['anchors'])
    require(np.allclose(H,b['H']) and tr['source']==b['trial'],'カメラ不一致')
    ids={r['id']:r for r in b['rows']}
    shots={s['id']:s for s in frozen['data']['shots']}
    require(len(ids)==len(b['rows']) and isinstance(a['edits'],list),'抽出不一致')
    out=[]
    for edit in a['edits']:
        r=ids.pop(edit['id'],None)
        require(r and type(edit['ptsUs']) is int and r['ptsUs']==edit['ptsUs'],'重複・打球・フレーム不一致')
        s=shots[r['id']]
        require(s['match']==b['matchId'] and all(s[k]==r[k] for k in ('player','time','side','point'))
                and abs(r['ptsUs']/1e6-r['time'])<.05,'打者または時刻が不一致')
        obj=dict(kind='feet',id=r['id'],time=r['time'],ptsUs=r['ptsUs'],point=r['point'],
                 player=r['player'],side=r['side'],trial=b['trial'],group='unstable',state=edit['state'],
                 initial=dict(feet=r['meters'],xy=r['xy']),answer={},quality='video-click')
        if edit['state']=='confirmed':
            require('xy' not in edit and edit.get('via')=='user-message','変更なしの明示確認が必要')
            obj.update(answer=obj['initial'].copy(),quality='accepted-estimate',via='user-message')
        elif edit['state']=='hidden':
            require('xy' not in edit,'不可視の座標')
            obj['comparable']=False
        else:
            xy=edit['xy']
            require(edit['state']=='corrected' and isinstance(xy,list) and len(xy)==2 and
                    all(type(x) is int and 0<=x<n for x,n in zip(xy,[w,h])),'画像座標不正')
            u,v=project(H,xy[0]*1280/w,xy[1]*720/h)
            require(abs(u)<=10 and 0<v*(1 if r['side']=='near' else -1)<=20,'選手側・位置範囲外')
            obj['answer']=dict(feet=[float(u),float(v)],xy=xy)
            obj['offsetM']=round(math.dist(r['meters'],[u,v]),4)
        out.append(obj)
    return b['matchId'],out

def build(base,a):
    source=a['source']
    require(isinstance(source,str) and re.fullmatch('[a-f0-9]{24,64}',source),'source不正')
    if a.get('format')=='feet-review-1' and base.name=='feet-base.json':
        method=feet
    elif a.get('format')=='match-studio-1' and base.name=='base.json':
        method=studio
    elif a.get('format')=='observer-stats-2' and base.name=='manifest.json':
        method=observer
    elif 'format' not in a and base.name=='frozen.json' and a.get('version')==2:
        method=lab
    elif a.get('format',match.ORDER_FORMAT)==match.ORDER_FORMAT and 'patches' in a and 'version' not in a:
        method=points
    else:raise ValueError('未対応形式・版')
    mid,records=method(base,a)
    run=base.resolve().parent.parent
    meta=run/'work/source.json'
    if meta.is_file():
        v=read(meta)
        expected='video-'+match.digest([v['size'],v['sampleHash'],v['duration']])[:24]
        if mid and mid.startswith('video-'):require(mid==expected,'原本の識別子不一致')
        mid=mid or expected
    return dict(schema=1,run=run.name,matchId=mid or run.name,source=source,format=method.__name__,
                base=base.resolve().relative_to(run).as_posix(),baseSHA256=sha(base),records=records)

def summarize(data):
    counts=Counter()
    for r in data['records']:
        if r['kind']=='feet':
            counts['feet.'+r['state']]+=1
            continue
        counts['positionsApproximate']+=int('positionHint' in r)
        if not r.get('comparable',True) or r.get('serve'):continue
        for k,v in r['answer'].items():
            key='.'.join([r['kind'],r.get('group','returned'),k])
            counts[key+'.answered']+=1
            if r['initial'][k]==v:counts[key+'.same']+=1
    return dict(counts)

def collect(base,patch,store=None):
    require(not {'下書き','テスト'}.intersection(patch.resolve().parts),'提出済み回答のみ対象')
    data=build(base,read(patch))
    data['records'].sort(key=lambda r:(r['kind'],str(r['id'])))
    store=store or base.resolve().parent.parent/'evaluation'
    folder=store/data['format']/data['source']
    require(folder.resolve() == folder.absolute(), '評価用の保存先にリンクがあります')
    folder.mkdir(parents=True,exist_ok=True)
    with locked_file(folder/'.lock'):
        files=sorted(folder.glob('v*.json'))
        fingerprint=match.digest(data)
        for p in files:
            prev=read(p)
            require(prev['baseSHA256']==data['baseSHA256'],'同一sourceの元版が変化')
            if prev['fingerprint']==fingerprint:
                print('登録済み・再計上なし',p)
                return p
        if files and data['format']=='lab':
            # A partial lab return replaces only submitted shot IDs, including explicit nulls.
            merged={r['id']:r for r in prev['records']}
            merged.update({r['id']:r for r in data['records']})
            data['records']=list(merged.values())
        data.update(fingerprint=fingerprint,received=datetime.now(timezone.utc).isoformat(),
                    previous=files[-1].name if files else None,summary=summarize(data))
        path=folder/f'v{len(files)+1:06}.json'
        with tempfile.NamedTemporaryFile('w',dir=folder,delete=False) as tmp:
            json.dump(data,tmp,indent=1,ensure_ascii=False,allow_nan=False)
            tmp.flush();os.fsync(tmp.fileno())
        os.replace(tmp.name,path)
        print('評価用に保存',path,len(data['records']),'件')
        return path

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('base',type=Path)
    parser.add_argument('patch',type=Path)
    parser.add_argument('--save-local', action='store_true', help='希望した試合の評価用差分を追加保存')
    args=parser.parse_args()
    if args.save_local:
        collect(args.base,args.patch)
    else:
        print('評価用の追加保存はオフです。')
