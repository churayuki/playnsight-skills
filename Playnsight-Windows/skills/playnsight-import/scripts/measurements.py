"""Playnsight file v2. Preserve the original match's environment, role and points."""
import base64
import hashlib
import json
import math
from prepare import SPEC, SupportRequired, prepare, require


def number(value, maximum):
    return type(value) in (float, int) and 0 <= value <= maximum and math.isfinite(value)


def point_values(p):
    """The wire format is a strict subset of local observations, never tracking evidence."""
    error = f"#{p['id']} 計測値を確認してください"
    supplied = p.get('measurements', {})
    require(isinstance(supplied, dict), error)
    m = supplied.copy()
    if p.get('speed'):
        require('speedKmh' not in m, error)
        m['speedKmh'] = p['speed']['estimatedInitialKmh']
    require(m.keys() <= {'speedKmh','serveCourse','firstFault','secondFault','distanceM','landings'}, error)
    fault = p['result'] == 'd'
    if 'speedKmh' in m:
        require(not fault and number(m['speedKmh'],400) and m['speedKmh'] > 0, error)
    if 'serveCourse' in m:
        require(not fault and m['serveCourse'] in ('dx','db','dc','ax','ab','ac'), error)
    for key in ('firstFault','secondFault'):
        if key in m:
            require(m[key] in ('net','long','wide','t') and
                    (p['service']==2 if key=='firstFault' else fault), error)
    if 'distanceM' in m:
        d = m['distanceM']
        require(isinstance(d,list) and len(d)==2 and all(v is None or number(v,100000) for v in d), error)
        if d == [None,None]:
            m.pop('distanceM')
    if 'landings' in m:
        require(isinstance(m['landings'],list), error)
        last = 1
        for row in m['landings']:
            require(not fault and isinstance(row,list) and len(row)==4, error)
            shot,x,y,estimated = row
            require(type(shot) is int and last < shot <= p['rally'] and
                    number(x,1) and number(y,1) and type(estimated) is bool, error)
            last = shot
        if not m['landings']:
            m.pop('landings')
    return m


def observations(data, report):
    match = data['matches'][0]
    if not report or match['match_format'] != 'singles2':
        return []
    require(report['status']=='confirmed' and not report.get('invalid') and
            report['matchId']==match['id'] and report['config'].get('revision',1)==match.get('revision',1)
            and len(report['points'])==len(match['points']), '計測した試合と確定版を確認してください')
    rows = []
    for p, q in zip(match['points'],report['points']):
        require(p['pt']==q['id'] and p['score_type']==q['result']
                and all(p[k]==q[k] for k in ('server','service','rally'))
                and q['winner']==p['server' if p['scorer']=='s' else 'receiver']
                and not q.get('unresolved') and q.get('confirmed',True) is True, '計測したポイントが一致しません')
        rows.append(point_values(q))
    return rows if any(rows) else []


def measured_file(data, rows, slot, env, target_file_version):
    # The internal score payload may use v4 or exceed QR capacity. It is never issued separately.
    original, info = prepare(data,slot,env,target_version=4,target_file_version=1)
    if isinstance(original,bytes):
        raw = original.split(b'\n',2)[2]
    else:
        raw = base64.urlsafe_b64decode(original.split('#')[1]+'===')
    meta,points = raw.split(b'\n',1)
    body = json.dumps([*json.loads(meta),rows],ensure_ascii=False,allow_nan=False,
                      separators=(',',':')).encode()+b'\n'+points
    scheme = 'com.lagrangeapps.playnsight'+('.dev' if env=='dev' else '')
    header = f"{SPEC['fileMagic']}/2 {scheme} {info['version']}\n".encode('ascii')
    payload = header+hashlib.sha256(header+body).hexdigest().encode()+b'\n'+body
    require(len(payload)<=SPEC['maxFileBytes'], '計測値入りファイルが容量を超えました。分割や切り捨てはしません')
    if env != 'dev' and target_file_version != 2:
        raise SupportRequired('measured','アプリの設定で .playnsight v1–v2 の表示を確認してください。')
    info.update(transport='file', fileVersion=2, check=hashlib.sha256(body).hexdigest()[:8])
    return payload,info
