"""Ball motion evidence for the fixed 1080p court. No labels as inputs."""
import numpy as np


def candidates(frames, left, top):
    """Moving yellow highlights, excluding static court markings and spare balls."""
    # Sparse temporal background to keep peak memory down.
    background = np.median(frames[::5], axis=0).astype(np.int16)
    results = []
    for frame in frames:
        r, g, b = frame.transpose(2, 0, 1)
        y, x = np.where((g > 148) & (r > 131) & (g > b.astype(np.int16) + 20))
        rgb = frame[y, x].astype(np.int16)
        dr, dg, db = (rgb - background[y, x]).T
        red, green, blue = rgb.T
        # Green gain and blue loss are both useful on a light background.
        chroma = green - blue
        strength = np.minimum(chroma, 115) + dg + .4 * (dg - db)
        good = ((dg > 11) & (dg-db > 9) & (green >= red-22) &
                (strength > 60) & (x >= 5) & (x < frame.shape[1]-5) &
                (y >= 5) & (y < frame.shape[0]-5))
        y, x, strength = y[good], x[good], strength[good]
        found = []
        if len(x):
            # local maximum, with radius sufficient for blurred near-side balls
            for i in strength.argsort()[::-1]:
                a, h = int(x[i]), int(y[i])
                if any(abs(a-u) <= 9 and abs(h-v) <= 9 for u,v,_ in found):
                    continue
                close = (abs(x-a) <= 5) & (abs(y-h) <= 5)
                if close.sum() < 3:
                    continue
                w = strength[close]
                found.append((round(float(np.average(x[close],weights=w)),1),
                              round(float(np.average(y[close],weights=w)),1),
                              int(w.max())))
                if len(found) >= 12:
                    break
        results.append([[u+left,v+top,s] for u,v,s in found])
    return results

def small_candidates(frames, left, top):
    """Small distant balls often lose chroma. Use compact moving white peaks too."""
    green = frames[:,:,:,1]
    base = np.median(green[::6], axis=0).astype(np.int16)
    out = []
    for frame, g in zip(frames, green):
        y, x = np.where((g > 160) & (g-base > 14))
        ok = (x >= 5) & (x < g.shape[1]-5) & (y >= 5) & (y < g.shape[0]-5)
        y, x = y[ok], x[ok]
        r, v, b = frame[y,x].astype(np.int16).T
        ring = np.sort([g[y+dy,x+dx] for dx,dy in
                        [(0,5),(0,-5),(5,0),(-5,0),(4,4),(-4,-4),(-4,4),(4,-4)]],axis=0)
        contrast = v - ring[5]
        score = contrast + .45*(v-base[y,x]) + .6*(v-b)
        ok = (contrast > 21) & (r > 135) & (v-r > -23) & (v-b > -13)
        x, y, score = x[ok], y[ok], score[ok]
        found = []
        for i in score.argsort()[::-1]:
            u, h = int(x[i])+left, int(y[i])+top
            if all(abs(u-a)+abs(h-c)>6 for a,c,_ in found):
                found.append([u,h,int(score[i])])
                if len(found)>=14:
                    break
        out.append(found)
    return out

def _rays(points, far):
    """Short, locally linear, independently supported pieces of the ball path."""
    rays = []
    radius = 2.4 if far else 3.8
    for i, frame in enumerate(points[:-5]):
        for x,y,s in frame:
            # Try several lengths so an occluded point does not split the trajectory.
            best = {}
            for gap in (5,7,9):
                if i+gap >= len(points):
                    continue
                for a,b,_ in points[i+gap]:
                    u,v = (a-x)/gap,(b-y)/gap
                    if not 1.4 < np.hypot(u,v) < (18 if far else 42):
                        continue
                    samples = []
                    for j in range(i,i+gap+1):
                        d = j-i
                        p = min((((m-x-u*d)**2+(n-y-v*d)**2,m,n,w)
                                 for m,n,w in points[j]),default=None)
                        if p and p[0] <= radius**2:
                            samples.append((j,*p[1:]))
                    if len(samples) < max(5,gap-2):
                        continue
                    t, xx, yy, strength = np.array(samples).T
                    if np.median(strength) < 77:
                        continue
                    dt = t-t.mean()
                    ux,vy = dt@xx/(dt@dt),dt@yy/(dt@dt)
                    residual = np.mean((xx-xx.mean()-ux*dt)**2+(yy-yy.mean()-vy*dt)**2)
                    score = len(t)/(1+residual*.25)
                    key = (round(ux), round(vy))
                    if key not in best or best[key][0] < score:
                        best[key] = (score,i,i+gap,xx.mean()-ux*t.mean(),
                                     yy.mean()-vy*t.mean(),ux,vy)
            rays.extend(best.values())
    return rays


def _point(ray, t):
    return ray[3]+ray[5]*t, ray[4]+ray[6]*t


def _bounce(rays, hit, far, center, earliest):
    # The net hides the actual ground contact in many distant views. Intersect
    # the descending and rising rays, limiting how far we extrapolate each.
    peaks = []
    for a in rays:
        if a[6] < (1.45 if far else 4) or a[2] > hit-3:
            continue
        for b in rays:
            if b[6] > (-1.5 if far else -2.6) or not -1 <= b[1]-a[2] <= (16 if far else 6):
                continue
            t = (b[4]-a[4])/(a[6]-b[6])
            if not a[2]-1 <= t <= b[1]+1 or not 3 <= hit-t <= 74:
                continue
            if t < earliest:
                continue
            if max(t-a[2],b[1]-t) > (10 if far else 4):
                continue
            x,y = _point(a,t)
            if not 24 < x < 1896:
                continue
            dx = abs(x-_point(b,t)[0])
            if not ((538 <= y <= 587) if far else (598 <= y <= 962)):
                continue
            if dx > (7 if far else 9) or abs(x-center) > (226 if far else 370):
                continue
            if abs(a[5]-b[5]) > 2.5+.55*abs(a[5]) or a[5]*b[5] < -1:
                continue
            # A very late turn can be the racket. Require a rising path before impact.
            if b[1] >= hit or (hit-t < 10 and (b[1] > hit-2 or far)):
                continue
            if hit-t < 10 and (a[6] < 8 or b[6] > -4 or b[1] < a[2]):
                continue
            # Avoid tracking shoes or the white net band as the incoming ball.
            if far and max(_point(a,a[1])[1],_point(b,b[2])[1]) > 536:
                continue
            score = (a[0]+b[0])/(1+.10*dx+.06*max(0,b[1]-a[2]))
            peaks.append((score,t,x,y,a,b))
    return max(peaks,default=None)


def _contact(rays, hit, far, center):
    turns = []
    for a in rays:
        if not hit-7 <= a[2] <= hit+2 or a[6] < (3.5 if far else 4):
            continue
        for b in rays:
            if not hit-2 <= b[1] <= hit+6 or b[1] < a[2]-1:
                continue
            change = np.hypot(a[5]-b[5],a[6]-b[6])
            if change < 6:
                continue
            err,t = min((np.hypot(*np.subtract(_point(a,t),_point(b,t))),t)
                        for t in np.arange(max(hit-3,a[2]-1),min(hit+3,b[1]+1)+.1,.5))
            x,y = _point(a,t)
            if err > 9 or abs(x-center) > (120 if far else 275):
                continue
            # Need the same incoming descent for at least a quarter second.
            support = 0
            for c in rays:
                if c[6] <= 1 or not t-18 <= c[1] <= t-14:
                    continue
                if np.hypot(*np.subtract(_point(c,c[2]),_point(a,c[2]))) < (10 if far else 35):
                    support += 1
            if support and (far or b[6] < -2):
                turns.append(((a[0]+b[0])/(1+.08*err+.1*abs(t-hit)),t,x,y,a,b))
    return max(turns,default=None)


def infer(points, hit, side, center, times, previous_time=None):
    """Return experimental evidence only. Null means insufficient observation."""
    if side not in ('far','near') or len(points)!=len(times) or not 0<=hit<len(points):
        raise ValueError('Invalid view or timeline')
    if not np.all((np.diff(times)>.012) & (np.diff(times)<.022)):
        raise ValueError('Expected continuous 60 fps footage')
    far = side == 'far'
    rays = _rays(points,far)
    # Avoid confusing another ball or the opponent's stroke with a bounce.
    earliest = 0 if previous_time is None else np.searchsorted(times,previous_time+.25)
    bounce = _bounce(rays,hit,far,center,earliest)
    contact = _contact(rays,hit,far,center)
    def event(z):
        if z is None:
            return None
        _,t,x,y,a,b = z
        return dict(offsetMs=round(1000*(np.interp(t,np.arange(len(times)),times)-times[hit])),
                    xy=[round(x),round(y)], gapFrames=b[1]-a[2],
                    rays=[[r[1]-hit,r[2]-hit,*map(lambda v:round(float(v),2),r[5:])] for r in (a,b)])
    result = dict(bounce=None,stroke=None,ground=event(bounce),turn=event(contact))
    if bounce:
        result['bounce'] = 'immediate' if result['ground']['offsetMs'] >= -150 else 'yes'
        if result['bounce']=='immediate':
            result['stroke']='volley'
    elif contact:
        _,t,x,y,a,b = contact
        if y < (464 if far else 480) and a[6] > abs(a[5])*1.5:
            result.update(bounce='no',stroke='smash')
        elif not far and 500 < y < 760 and a[6] > 14 and abs(a[5]-b[5])>6:
            result.update(bounce='no',stroke='volley')
    return result
