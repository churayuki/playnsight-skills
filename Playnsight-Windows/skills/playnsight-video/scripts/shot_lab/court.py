"""Optional fixed-camera tracking. User-independent anchors on a 1280x720 proxy."""
import argparse
from pathlib import Path
import subprocess as sp
import numpy as np


def transform(anchors):
    if len(anchors)<6:
        raise ValueError('コートの対応点は両側で合計6点以上必要です')
    m=[];v=[]
    for x,y,u,w in anchors:
        if not (0<=x<1280 and 0<=y<720 and abs(u)<=5.49 and abs(w)<=11.89):
            raise ValueError('対応点の範囲を確認してください')
        m.extend([[x,y,1,0,0,0,-x*u,-y*u],[0,0,0,x,y,1,-x*w,-y*w]])
        v.extend([u,w])
    h,_,rank,_=np.linalg.lstsq(m,v,rcond=None)
    if rank<8 or min(v[1::2])>=0 or max(v[1::2])<=0:
        raise ValueError('両側のライン交点を指定してください')
    H=np.r_[h,1].reshape(3,3)
    err=max(np.linalg.norm(project(H,x,y)-[u,w]) for x,y,u,w in anchors)
    if not np.isfinite(err) or err>1.0:
        raise ValueError('コート校正誤差が大きすぎます')
    return H,float(err)


def project(H,x,y):
    a,b,c=H@[x,y,1]
    return np.array([a/c,b/c])


def foot(im,bg,H,params,side):
    l,t,r,b,width,threshold,shoe=params
    if not (0<=l<r<=1280 and 0<=t<b<=720 and 3<=width<r-l and threshold>0):
        raise ValueError('追跡領域を確認してください')
    z=im[t:b,l:r]
    mask=(z<110)&(bg[t:b,l:r]-z>19)
    main=mask.copy()
    if side=='far':
        # Limit the search for a torso to above the net and suppress foreground
        # silhouettes continuing into the near half. Keep lower pixels for feet.
        columns=np.arange(l,r)
        def depth_line(d):
            row=H[1]+d*H[2]
            return -(row[0]*columns+row[2])/row[1]
        cut=np.minimum(b,depth_line(3))
        mask &= (np.arange(t,b)[:,None] < cut[None,:])
        main=mask & (np.arange(t,b)[:,None] < cut[None,:]-width)
        below=im[b:min(b+width,720),l:r]
        main[:,(below<75).sum(0)>.55*width]=False
    weights=np.convolve(main.sum(0),np.ones(width),'same')
    x=int(weights.argmax())
    if weights[x]<threshold:return None
    start=max(0,x-width//2)
    yy,xx=np.where(mask[:,start:x+width//2])
    if len(yy)<8:return None
    if side=='far' and (np.median(yy)>.78*(b-t) or np.percentile(yy,10)>.64*(b-t)):
        return None
    lower=xx[yy>np.median(yy)]
    px=(.6*np.median(xx)+.4*np.median(lower if len(lower) else xx))+l+start
    py=np.percentile(yy,97.5 if side=='far' else 98)+t+shoe
    pos=project(H,px,py)
    if abs(pos[0])<=8 and (3 if side=='far' else 0)<pos[1]*(-1 if side=='far' else 1)<17.5:
        return pos.tolist()


def track(video,camera,folder,output):
    from lab import read,save
    from verify import digest
    frozen=read(folder/'frozen.json')
    obj=frozen['data']
    if frozen['checksum']!=digest(obj):raise ValueError('予測データが変わっています')
    cfg=read(camera)
    H,err=transform(cfg['anchors'])
    groups={}
    for r in obj['shots']:groups.setdefault(r['point'],[]).append(round(r['time']*6))
    wanted={i for seq in groups.values() for i in range(max(0,seq[0]-1),seq[-1]+2)}
    tracks=track_frames(video,cfg,H,wanted)
    if output.exists():raise FileExistsError(output)
    save(output,dict(source=obj['source'],hz=6,tracks=tracks,calibration=cfg,maxAnchorError=err))


def track_frames(video,cfg,H,wanted):
    def stream(indices):
        cmd=['ffmpeg','-nostdin','-v','error','-i',str(video),'-t',str((max(indices)+2)/6),
             '-vf','fps=6:round=near,scale=1280:720,format=gray','-an','-f','rawvideo','-']
        with sp.Popen(cmd,stdout=sp.PIPE) as p:
            i=0
            while True:
                data=p.stdout.read(720*1280)
                if not data:break
                if i in indices:yield i,np.frombuffer(data,np.uint8).reshape(720,1280)
                i+=1
            if p.wait() or i<=max(indices)-1:raise ValueError('追跡動画が短いか処理に失敗しました')
    sample=sorted(wanted)[::max(1,len(wanted)//51)]
    bg=np.median(np.stack([im for _,im in stream(set(sample))]),axis=0).astype('i2')
    tracks={'near':{},'far':{}}
    for i,im in stream(wanted):
        for s in tracks:tracks[s][str(i)]=foot(im,bg,H,cfg[s],s)
    return tracks


if __name__=='__main__':
    arg=argparse.ArgumentParser()
    for field in ('video','camera','folder','output'):arg.add_argument(field,type=Path)
    track(**vars(arg.parse_args()))
