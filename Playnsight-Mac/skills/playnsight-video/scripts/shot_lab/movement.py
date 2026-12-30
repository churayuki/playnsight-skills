"""Court movement estimates. All times are original seconds, all tracks at 6 Hz."""
import numpy as np

HZ = 6
WIDTH = 4.115
DEPTH = 11.885


def zone(position):
    if position is None:
        return None
    y = position[1]
    return 'サービスライン以内' if y <= 6.4/DEPTH else 'サービス線〜ベースライン' if y <= 1 else 'ベースライン後方'


def pieces(track, side, start, stop):
    part = []
    far = side == 'far'
    for t in range(start,stop+1):
        xy = track.get(str(t))
        if xy is not None:
            if len(xy)!=2 or not np.isfinite(xy).all():
                raise ValueError('追跡座標を確認してください')
            if abs(xy[0])>8.5 or not (0<xy[1]*(-1 if far else 1)<17.5) or (far and xy[1]>-3):
                xy = None
        if xy is None or (part and np.linalg.norm(np.subtract(xy,part[-1]))>(2.6 if far else 1.7)):
            if len(part)>=4:
                yield part
            part=[]
        if xy is not None:
            part.append(xy)
    if len(part)>=4:
        yield part


def distance(path, width=2):
    pts=np.asarray(path)
    med=np.stack([np.median(pts[max(0,i-1):i+2],axis=0) for i in range(len(pts))])
    kernel=np.exp(-.5*(np.arange(-width,width+1)/(.6*width))**2)
    smooth=np.column_stack([np.convolve(np.pad(a,width,mode='edge'),kernel/kernel.sum(),'valid') for a in med.T])
    return float(np.linalg.norm(np.diff(smooth,axis=0),axis=1).sum())


def estimate(rows, tracks):
    # Calculate total only over observed stretch(es) of a rally. For attribution
    # require continuous observation from one impact to the opponent's next impact.
    rallies={}
    for r in rows:
        rallies.setdefault(r['point'],[]).append(r)
    totals=[]
    for group in rallies.values():
        if len(group)<2:
            continue
        frames=[round(HZ*r['time']) for r in group]
        for r in group[:2]:
            side=r['side']
            segments=list(pieces(tracks[side],side,frames[0],frames[-1]))
            meters=[sum(distance(a,w) for a in segments) for w in (1,2,3)]
            totals.append(dict(point=r['point'],player=r['player'],side=side,set=r['set'],
                          ticks=frames[-1]-frames[0],used=sum(len(a)-1 for a in segments),
                          meters=meters[1],weak=meters[0],strong=meters[2]))
        for i,(hit,reply) in enumerate(zip(group,group[1:])):
            if hit['player']==reply['player'] or hit['side']==reply['side']:
                raise ValueError('同一ポイントの交互打球を確認してください')
            begin,end=frames[i:i+2]
            hit['reply']=reply['id']
            hit['elapsed']=round(reply['time']-hit['time'],3)
            seq=list(pieces(tracks[reply['side']],reply['side'],begin,end))
            if len(seq)==1 and len(seq[0])==end-begin+1:
                hit['otherMeters']=round(distance(seq[0]),3)
    for r in rows:
        a=r['attributes']['position']
        if a is None or r['origin']!='review':
            continue
        t=round(HZ*r['time'])
        side=r['side']
        samples=[tracks[side].get(str(j)) for j in range(t-1,t+2)]
        seen=[v for v in samples if v is not None]
        if seen:
            measured=np.median(seen,0)
            foot=np.array(a)*[WIDTH,DEPTH*(-1 if side=='far' else 1)]
            r['offset']=round(float(np.linalg.norm(measured-foot)),4)
            r['autoZone']=zone([0.,abs(measured[1])/DEPTH])
    return totals
