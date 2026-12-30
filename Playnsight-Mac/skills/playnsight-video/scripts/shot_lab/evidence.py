"""Inspect candidate contacts and transfer a separate 49-frame model. No edits."""
import argparse
from pathlib import Path
import subprocess as sp
import numpy as np
from PIL import Image,ImageDraw
from fractions import Fraction
from lab import probe,read,save,input_policy
from flight import candidates,small_candidates,infer
from swing_motion import features,point_scores,competing_path
from verify import digest


def inspect(video,folder,output,ids,reference=None,aligned=False,mute=False):
    mask, muted = input_policy(folder)
    mute = mute or muted
    info=probe(video)
    if abs(float(Fraction(info['r_frame_rate']))-60)>.15:
        raise ValueError('49コマ比較は60fps用です。異なるfpsは原本時刻で見直してください')
    w,h=info['width'],info['height']
    if aligned and (w,h)!=(1920,1080):raise ValueError('--aligned は専用の固定画角（1920×1080）でのみ使用できます')
    records={r['id']:r for r in read(folder/'shots.json')}
    if not ids or not set(ids)<=records.keys():raise ValueError('対象打球を確認してください')
    frozen=None
    if reference:
        snap=read(folder/'frozen.json')
        if digest(snap['data'])!=snap['checksum']:raise ValueError('推定が変わっています')
        frozen={r['id']:r for r in snap['data']['shots']}
        lib=np.load(reference,allow_pickle=False)
        if 'match' not in lib or str(lib['match'])==next(iter(frozen.values()))['match']:
            raise ValueError('同じ試合または試合IDがありません')
    output.mkdir(parents=True,exist_ok=False)
    for k in ids:
        r=records[k];time=r['time'];x,y,size=r['crop']
        if frozen and frozen[k]['time']!=time:raise ValueError('打点時刻が変わっています')
        # Source frames, including up to 1.25 seconds before the proposed impact.
        begin=max(0,time-1.26)
        cmd=['ffmpeg','-nostdin','-v','error','-ss',str(begin),'-i',str(video)]
        buf=sp.check_output(cmd+['-an','-vf',mask+f'crop={size}:{size}:{x}:{y}:exact=1','-t','1.72',
                                '-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-'])
        frames=np.frombuffer(buf,np.uint8).reshape(-1,size,size,3)
        # Use exact PTS, including VFR material. Do not infer position by proxy FPS.
        import re
        p=sp.run(['ffmpeg','-nostdin','-hide_banner','-ss',str(begin),'-copyts','-i',str(video),
                  '-an','-vf','showinfo=checksum=0','-frames:v',str(len(frames)),'-f','null','-'],
                  stderr=sp.PIPE,check=True)
        log=p.stderr.decode(errors='replace')
        rate=re.search(r'config in time_base: (\d+)/(\d+)',log)
        ts=[int(v)*int(rate[1])/int(rate[2])for v in re.findall(r' n:\s*\d+ pts:\s*(-?\d+) pts_time:',log)][:len(frames)]
        if len(ts)!=len(frames):raise ValueError('原本の時刻列が不一致です')
        hit=int(np.argmin(np.abs(np.array(ts)-time)))
        if abs(ts[hit]-time)>.023:raise ValueError('原映像と打点が一致しません')
        entry=dict(time=time,hit=hit,times=ts)
        if not mute:
            sound=sp.run(cmd+['-vn','-ac','1','-ar','16000','-t','1.72','-f','s16le','-'],capture_output=True)
            a=np.frombuffer(sound.stdout,'<i2').astype(float)
            if len(a)>=320:
                peaks=np.std(np.diff(a[:len(a)//160*160].reshape(-1,160)),axis=1)
                entry['audioCandidates']=[round(begin+i*.01,4) for i in peaks.argsort()[::-1][:5] if peaks[i]>0]
        far=r['side']=='far'
        pts=(small_candidates if far else candidates)(frames,x,y)
        entry['movingSpots']=pts
        if aligned:
            prev=records.get(str(r['point'])+'-'+str(r['shot']-1),{})
            if r['shot']>1:
                trial=infer(pts,hit,r['side'],x+size/2,ts,prev.get('time'))
                trial['conflict']=competing_path(pts,hit,trial['ground'])
                entry['trial']=trial
        panel=Image.new('RGB',(8*158,6*177),'#122630')
        draw=ImageDraw.Draw(panel)
        indices=list(range(0,max(0,hit-13),4)) + list(range(max(0,hit-13),min(hit+17,len(ts))))
        for n,j in enumerate(indices[-48:]):
            px,py=n%8*158,n//8*177
            panel.paste(Image.fromarray(frames[j]).resize((158,158)),(px,py))
            draw.text((px+4,py+159),f'{j-hit:+d}  {ts[j]:.3f}',fill='yellow' if hit==j else 'white')
        panel.save(output/(k+'.jpg'),quality=95)
        if reference and frozen[k]['predicted']['hand'] and hit>=24 and hit+24<len(ts) and np.all((np.diff(ts)>.012)&(np.diff(ts)<.022)):
            stack=np.stack([np.asarray(Image.fromarray(f).resize((256,256),Image.Resampling.LANCZOS)) for f in frames[hit-24:hit+25]])
            vec=features(stack,r['side'],frozen[k]['predicted']['hand'])[0]
            labels=np.r_[lib['labels'],0]
            pool=np.arange(len(labels))<len(labels)-1
            m=point_scores(np.concatenate([lib['motion'],vec[None]]),pool.astype(int),labels,pool)[-1]
            entry['motionMargin']=float(m) if np.isfinite(m) else None
        save(output/(k+'.json'),entry)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for f in ('video','folder','output'):parser.add_argument(f,type=Path)
    parser.add_argument('ids',nargs='+')
    parser.add_argument('--reference',type=Path)
    parser.add_argument('--aligned',action='store_true')
    parser.add_argument('--mute',action='store_true')
    inspect(**vars(parser.parse_args()))
