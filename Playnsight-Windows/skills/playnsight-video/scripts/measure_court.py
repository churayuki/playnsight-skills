"""Project verified bounces and estimate movement from the same masked review video."""
import math

from footage import read, require
from shot_lab import court, movement


def valid_contacts(p):
    times = p.get('contacts', [])
    return (p.get('near') in ('b','r') and isinstance(times,list) and len(times)==p['rally'] and len(times)>0 and
            all(type(t) in (int,float) and p['start']<=t<=p['stop'] for t in times)
            and all(a<b for a,b in zip(times,times[1:])))


def contacts(p):
    require(valid_contacts(p), f"#{p['id']} 手前の選手と打点時刻を確認してください")
    return p['contacts']


def enable_tracking(root, rows):
    """Enable only for calibrated points. Keep explicit choices and existing distances."""
    path = root/'work/camera.json'
    eligible = [p for p in rows if 'track' not in p and p['result']!='d'
                and 'distanceM' not in p.get('measurements',{}) and valid_contacts(p)
                and len(p['contacts'])>=2]
    if not eligible or not path.is_file() or path.is_symlink():
        return
    camera = read(path)
    if not all(camera.get(k) for k in ('anchors','near','far')):
        return
    for p in eligible:
        p['track'] = True


def landings(p, matrix):
    times = contacts(p)
    out = []
    last = 1
    for shot,t,u,v,estimated in p['bounces']:
        require(type(shot) is int and last<shot<=len(times) and type(estimated) is bool
                and all(type(a) in (int,float) and math.isfinite(a) for a in (u,v,t))
                and 0<=u<1280 and 0<=v<720 and times[shot-1]<t
                and (t<times[shot] if shot<len(times) else t<=p['stop']),
                f"#{p['id']} 打順・着弾時刻・座標を確認してください")
        last = shot
        x,y = court.project(matrix,u,v)
        # Positive y is the camera end. Rotate both axes for the far hitter.
        hitter_near = (p['near']==p['server']) == (shot%2==1)
        if not hitter_near:
            x,y = -x,-y
        if abs(x)<=movement.WIDTH and -movement.DEPTH<=y<=0:
            out.append([shot,round(float(.5+x/(2*movement.WIDTH)),5),
                        round(float(1+y/movement.DEPTH),5),estimated])
    return out


def distances(p,tracks):
    times = contacts(p)
    first,last = (round(t*movement.HZ) for t in (times[0],times[-1]))
    result = [None,None]
    if last-first >= 3:
        for side in ('near','far'):
            parts = list(movement.pieces(tracks[side],side,first,last))
            if len(parts)==1 and len(parts[0])==last-first+1:
                player_slot = int((p['near']=='r') == (side=='near'))
                result[player_slot] = round(movement.distance(parts[0]),3)
    return result


def collect(root, rows):
    path = root/'work/camera.json'
    require(path.is_file() and not path.is_symlink(),'同じ試合のコート校正を確認してください')
    camera = read(path)
    matrix,_ = court.transform(camera['anchors'])
    wanted = set()
    for p in rows:
        if p.get('bounces'):
            values = p.setdefault('measurements',{})
            require('landings' not in values,'着弾が重複しています')
            values['landings'] = landings(p,matrix)
        if p.get('track') is True:
            times = contacts(p)
            wanted.update(range(round(times[0]*movement.HZ),round(times[-1]*movement.HZ)+1))
    if not wanted:
        return
    proxy = root/'確認用/proxy.mp4'
    require(proxy.is_file() and not proxy.is_symlink(), '確認動画を確認してください')
    tracks = court.track_frames(proxy,camera,matrix,wanted)
    for p in rows:
        if p.get('track') is True:
            values = p.setdefault('measurements',{})
            require('distanceM' not in values,'移動距離が重複しています')
            values['distanceM'] = distances(p,tracks)
