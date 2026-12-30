"""Re-score predictions against one returned version, separated by group."""
import argparse,json,math
from pathlib import Path
import numpy as np

def score_feedback(predictions, datasets):
    """Evaluate within a single source. Never pool correction-only subsets with blind samples."""
    lookup={}
    for d in datasets:
        for r in d['records']:
            k=(d['source'],r['kind'],r['id'])
            if k in lookup: raise ValueError('ambiguous source')
            lookup[k]=r
    seen={}
    for p in predictions:
        k=(p['source'],p['type'],p['id'])
        if k not in lookup or k in seen:raise ValueError('unknown/duplicate source or ID')
        r=lookup[k]
        if type(p['id'])!=type(r['id']):raise ValueError('ID type')
        if r['time'] is None:
            if p['decisionFrame']!=r['decisionFrame']:raise ValueError('frame')
        elif not math.isfinite(p['time']) or abs(p['time']-r['time'])>.001:raise ValueError('time')
        seen[k]=p
    results={}
    for (source,kind,i),r in lookup.items():
        if r.get('serve') or not r.get('comparable',True):continue
        p=seen.get((source,kind,i),{})
        for field,value in r['answer'].items():
            if kind=='feet':
                if field!='feet':continue
                label='feet.unstable.'+r['side']
                if r.get('state')=='confirmed':
                    label+='.accepted_estimate'
                stats=results.setdefault(source,{}).setdefault(label,dict(n=0,reported=0,within1m=0,distances=[]))
                stats['n']+=1
                if p.get('feet') is not None:
                    err=math.dist(value,p['feet'])
                    if not math.isfinite(err):raise ValueError('invalid feet')
                    stats['reported']+=1
                    stats['within1m']+=int(err<=1)
                    stats['distances'].append(err)
                continue
            label='.'.join([kind,r.get('group','returned'),field])
            stats=results.setdefault(source,{}).setdefault(label,dict(n=0,reported=0,hits=0))
            stats['n']+=1
            name='shotType' if kind=='hit' and field=='type' else field
            if p.get(name) not in (None,''):
                stats['reported']+=1
                stats['hits']+=int(p[name]==value)
    for group in results.values():
        for stats in group.values():
            if 'distances' in stats:
                values=stats.pop('distances')
                stats['median_m']=float(np.median(values)) if values else None
    return results

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('receipt',type=Path)
    parser.add_argument('predictions',type=Path)
    args=parser.parse_args()
    rows=[json.loads(line) for line in args.predictions.read_text().splitlines() if line.strip()]
    result=score_feedback(rows,[json.loads(args.receipt.read_text())])
    print(json.dumps(result,ensure_ascii=False,indent=2))
