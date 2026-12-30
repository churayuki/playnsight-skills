"""Experimental 60 fps swing features for the fixed camera, no score inputs."""
import numpy as np


def _centers(gray, far):
    """Locate the dark jersey near the crop centre and smooth its track."""
    top, bottom, radius = (118, 160, 7) if far else (70, 136, 13)
    darkness = np.maximum(112-gray[:,top:bottom], 0).mean(axis=1)
    c = np.arange(256)
    peaks = []
    for i, stripe in enumerate(darkness):
        mass = np.convolve(stripe,np.ones(radius*2+1)/(radius*2+1),'same')
        peak = (mass*np.exp(-.5*((c-128)/(40 if far else 70))**2)).argmax()
        peaks.append(peak)
    return np.convolve(np.pad(peaks,3,mode='edge'),np.ones(7)/7,'valid')


def features(rgb, side, hand):
    """49 square frames, impact at 24. Reflect to put the hitting side at right."""
    if rgb.shape!=(49,256,256,3) or side not in ('near','far') or hand not in ('f','b'):
        raise ValueError('Expected 49 RGB frames with side and hand')
    far = side=='far'
    gray = (rgb[...,0]*.3+rgb[...,1]*.59+rgb[...,2]*.11).astype('f')
    cx = _centers(gray,far)
    height, cy = (64,139) if far else (144,104)
    sign = 1 if (hand=='f')!=far else -1
    # Strips span the racket-side arm, trunk and opposite side. Track translation
    # separately, but take temporal differences at fixed court coordinates.
    y,x = np.mgrid[-6:6,-7:8]
    u = np.rint(cx[:,None,None,None,None] + sign*height*(x[None,:,:,None,None]+
                np.linspace(-.44,.44,5)[None,None,None,:,None])*.1).astype(int)
    v = np.rint(cy+height*(y[None,:,:,None,None]+
                np.linspace(-.44,.44,5)[None,None,None,None,:])*.1).astype(int)
    i = np.arange(49)[:,None,None,None,None]
    valid = (u>=0)&(u<256)
    u = u.clip(0,255)
    before=gray[(i-2).clip(0),v,u]
    after=gray[(i+2).clip(max=48),v,u]
    # Limit influence of white lines and reflections.
    motion=(np.clip(abs(after-before)-9,0,100)*valid).mean(axis=(3,4))
    moving_dark=(np.clip(135-np.minimum(before,after),0,90)*
                 np.clip((abs(after-before)-6)/30,0,1)*valid).mean(axis=(3,4))
    windows=[(6,13),(13,19),(19,23),(23,26),(26,30),(30,36),(36,43)]
    blocks=[]
    for channel in (motion,moving_dark):
        maps=np.array([channel[a:b].mean(axis=0) for a,b in windows])
        maps=maps/(maps.mean()+.1)
        blocks.append(maps.reshape(7,6,2,5,3).mean((2,4)))
    grids=np.array(blocks)
    # Vertical centre of moving pixels on the hitting side. Positive is up.
    arm=motion[:,:,10:]
    mass=arm.sum(axis=(1,2))
    ypos=-(arm*y[None,:,10:]).sum(axis=(1,2))/np.maximum(mass,1)
    return grids,cx,ypos,mass


def point_scores(vectors, points, labels, refs, ridge=.35):
    """Class-balanced kernel ridge, withholding every example from the query point.
    Returns signed margins, not probabilities. +1 is spin and -1 is slice.
    """
    x=np.asarray(vectors,dtype=float).reshape(len(points),-1)
    p=np.asarray(points)
    y=np.asarray(labels)
    train=np.asarray(refs,dtype=bool)
    if not np.isfinite(x).all() or y.shape!=p.shape or train.shape!=p.shape or ridge<=0:
        raise ValueError('Invalid swing examples')
    x=x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-8)
    out=np.full(len(p),np.nan)
    for group in np.unique(p):
        take=train & (p!=group) & np.isin(y,[-1,1])
        subset=x[take]
        target=y[take]
        if min(np.sum(target==c) for c in (-1,1))<3:
            continue
        weights=np.array([np.mean(target==c)*2 for c in target])
        mean=np.average(subset,axis=0,weights=1/weights)
        subset=subset-mean
        alpha=np.linalg.solve(subset@subset.T+ridge*np.diag(weights),target)
        out[p==group]=(x[p==group]-mean)@(subset.T@alpha)
    return out

def competing_path(frames, hit, ground):
    """Reject a putative bounce when another moving object crosses the same
    time window high above ground. Coordinates are original 1080p pixels.
    """
    if not ground or not 0 <= hit < len(frames):
        return False
    pivot = hit + round(ground['offsetMs']*.06)
    if pivot < 6 or pivot+6 >= hit:
        return False
    height = ground['xy'][1]
    for x,y,_ in frames[pivot-6]:
        for u,v,_ in frames[pivot+6]:
            vx,vy=(u-x)/12,(v-y)/12
            if (max(y,v)>height-40 or vy<.6 or not 2<np.hypot(vx,vy)<14):
                continue
            count=0
            for j in range(1,12):
                if any((a-x-vx*j)**2+(b-y-vy*j)**2<16 and q>75
                       for a,b,q in frames[pivot-6+j]):
                    count+=1
            if count>=8:
                return True
    return False


def replacement(stroke, bounce, margin, flow, shifts, conflict=False):
    """Only suggest a change to a volley contradicted by a prior bounce.
    Preserve no-bounce drives, half-volleys, and the existing spin/slice calls.
    """
    if stroke!='volley' or bounce!='yes' or conflict or len(shifts)!=4:
        return None
    values=np.array([margin,flow,*shifts],dtype=float)
    if not np.isfinite(values).all():
        return None
    if np.all(values>0):
        return 'spin'
    if np.all(values<0):
        return 'slice'
    return None
