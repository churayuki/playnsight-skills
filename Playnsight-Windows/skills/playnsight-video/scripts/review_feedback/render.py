"""Build an offline correction page from an immutable single-camera trial."""
import argparse,base64,json,math,re,subprocess as sp,sys
from pathlib import Path
from collections import Counter
import numpy as np
from PIL import Image,ImageDraw
HERE=Path(__file__).resolve().parent
from feedback import match,read,require,sha
from verify import digest
from court import transform,project
from footage import probe
from lab import input_policy

def candidates(shots,tracks,H,w,h,limit=8):
    groups={'near':[],'far':[]}
    counts=Counter(total=len(shots))
    inv=np.linalg.inv(H)
    for s in shots:
        side=s['side']; t=round(s['time']*6)
        window=[tracks[side].get(str(j)) for j in range(t-1,t+2)]
        seen=[p for p in window if p is not None]
        if not seen:
            counts['missing']+=1
            continue
        require(np.isfinite(seen).all(),'追跡値が不正')
        center=np.median(seen,axis=0)
        if len(seen)<3:
            reason='打点付近で追跡が途切れた' if window[1] is None else '前後の位置が一部欠測'
            score=(2.2 if window[1] is None else 1.2)+.4*(3-len(seen))
        else:
            a,b,c=np.array(seen)
            jump=max(math.dist(a,b),math.dist(b,c))
            bend=math.dist(b,(a+c)/2)
            if jump<1.35 and bend<.85:
                counts['stable']+=1
                continue
            reason='前後で推定位置が急変' if jump>=1.35 else '打点付近で位置が揺れた'
            score=max(jump/1.35,bend/.85)+.6
        x,y=project(inv,*center)*[w/1280,h/720]
        if not (0<=x<w and 0<=y<h):
            counts['offscreen']+=1
            continue
        if x<.06*w or x>.94*w or y>.925*h or (side=='near' and len(seen)==1):
            counts['edgeOrIsolated']+=1
            continue
        groups[side].append(dict(id=s['id'],point=s['point'],shot=s['shot'],player=s['player'],
            side=side,time=s['time'],xy=[round(x,2),round(y,2)],meters=center.tolist(),window=window,
            tick=t,reason=reason,score=round(score,5)))
    counts['unstable']=sum(map(len,groups.values()))
    for rows in groups.values():rows.sort(key=lambda r:(-r['score'],r['time']))
    selected=[]; used=set()
    while any(groups.values()) and len(selected)<limit:
        for rows in groups.values():
            while rows and len(selected)<limit:
                row=rows.pop(0)
                if row['point'] not in used:
                    selected.append(row);used.add(row['point']);break
    counts['selected']=len(selected)
    return selected,dict(counts)

def extract(video,info,r,out,i,mask=''):
    w,h=info['width'],info['height']
    start=max(0,r['time']-.52)
    args=['ffmpeg','-nostdin','-hide_banner','-ss',str(start),'-t','1.06','-copyts','-start_at_zero',
          '-i',str(video),'-map','0:'+str(info['videoIndex']),'-an','-vf',mask+'settb=1/1000000,showinfo=checksum=0',
          '-pix_fmt','yuv420p','-fps_mode','passthrough','-f','rawvideo','-']
    a=sp.run(args,capture_output=True,check=True)
    pts=list(map(int,re.findall(rb'n:\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:',a.stderr)))
    n=w*h*3//2
    require(len(pts)>2 and len(a.stdout)==len(pts)*n,'映像の時刻・サイズが不一致')
    k=min(range(len(pts)),key=lambda j:abs(pts[j]/1e6-r['time']))
    require(abs(pts[k]/1e6-r['time'])<.05,'打点フレームを確認')
    r['ptsUs']=pts[k]
    common=['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pix_fmt','yuv420p','-s',f'{w}x{h}',
            '-framerate',str((len(pts)-1)*1e6/(pts[-1]-pts[0])),'-i','-']
    rgb=sp.check_output(common+['-pix_fmt','rgb24','-f','rawvideo','-'],input=a.stdout[k*n:(k+1)*n])
    im=Image.frombytes('RGB',(w,h),rgb)
    im.save(out/f'{i}.jpg',quality=96,subsampling=0)
    sp.run(common+['-vf','fps=30,scale=min(1280\\,iw):-2','-c:v','libx264','-preset','veryfast','-crf','20',
                   '-movflags','+faststart',str(out/f'{i}.mp4')],input=a.stdout,check=True)
    x,y=r['xy']
    width=round(w*(.43 if r['side']=='near' else .21))
    height=round(width*9/16)
    left=max(0,min(w-width,round(x-width/2)))
    top=max(0,min(h-height,round(y-height*.59)))
    r['view']=[left,top,width,height]
    return im.crop((left,top,left+width,top+height)).resize((410,230))

def prepare(lab,out):
    mask, _ = input_policy(lab)
    run=lab.parent
    meta=read(run/'work/source.json')
    video=Path(meta['path'])
    info=probe(video)
    require(all(info[k]==meta[k] for k in ('size','sampleHash','duration','width','height')) and not info['rotation'],'原本不一致・回転映像')
    matchid='video-'+match.digest([meta['size'],meta['sampleHash'],meta['duration']])[:24]
    f=read(lab/'frozen.json');data=f['data'];tr=read(lab/'tracks.json')
    require(f['checksum']==digest(data) and not data['replay'] and tr['source']==data['source'] and tr['hz']==6,'試合版・追跡時刻不一致')
    require({s['match'] for s in data['shots']}=={matchid},'原本と予測のID不一致')
    H,err=transform(tr['calibration']['anchors'])
    w,h=info['width'],info['height']
    require(w/h==16/9,'16:9の固定画角のみ対応')
    rows,counts=candidates(data['shots'],tr['tracks'],H,w,h)
    print(counts,flush=True)
    if not rows:return False
    out.mkdir(exist_ok=False)
    sheet=Image.new('RGB',(820,230*((len(rows)+1)//2)))
    for i,r in enumerate(rows):
        tile=extract(video,info,r,out,i,mask)
        x,y=r['xy'];l,t,u,v=r['view']
        px,py=(x-l)*410/u,(y-t)*230/v
        ImageDraw.Draw(tile).ellipse((px-6,py-6,px+6,py+6),outline='yellow',width=2)
        sheet.paste(tile,(i%2*410,i//2*230))
        print(i,r['id'],r['reason'],flush=True)
    sheet.save(out/'selection.jpg',quality=94)
    body=dict(format='feet-review-1',matchId=matchid,trial=data['source'],lab=lab.name,
              frozen=f['checksum'],tracksSHA256=sha(lab/'tracks.json'),sampleHash=meta['sampleHash'],
              title=run.name,size=[w,h],H=H.tolist(),counts=counts,rows=rows,names=data['names'])
    body['source']=match.digest(body)[:24]
    (out/'feet-base.json').write_text(json.dumps(body,ensure_ascii=False,indent=1))
    return True

def publish(out):
    body=read(out/'feet-base.json')
    for i,r in enumerate(body['rows']):
        for ext,mime in [('jpg','image/jpeg'),('mp4','video/mp4')]:
            r[ext]='data:'+mime+';base64,'+base64.b64encode((out/f'{i}.{ext}').read_bytes()).decode()
    template=(HERE/'page.html').read_text()
    page=template.replace('/*DATA*/',json.dumps(body,ensure_ascii=False).replace('<',r'\u003c'))
    (out/'index.html').write_text(page)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('lab',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--prepare-only',action='store_true')
    a=p.parse_args()
    if prepare(a.lab,a.out) and not a.prepare_only:publish(a.out)
