"""Compare independent readings and build a self-contained local reviewer."""
from attributes import FIELDS, KEYS, STROKES, KINDS, annotate, compact, scores, unpack
from lab import (argparse, bisect, collections, csv, digest, Fraction, HOME, json, LABELS, REVIEW_CODES, SHOT_CODES,
                 np, Path, probe, read, rows, save)


def normalize(code):
    return REVIEW_CODES.get(code,code) if code not in ("fx","bx") else code


def labels(text, shots):
    # One token per shot, in sequence. '?' flags a tentative reading.
    tokens = text.split()
    if len(tokens) != len(shots):
        raise ValueError(f"{len(tokens)} / {len(shots)}")
    for token,r in zip(tokens,shots):
        c = token.rstrip("?")
        if c not in SHOT_CODES or (c=="s") != (r["shot"]==1):
            raise ValueError((r["id"],token))
        r.update(pred=c,priority=token.endswith("?") or c in ["x","fx","bx"])


def attach_examples(shots, motion, library):
    # Reference retrieval only. Never replace the recorded prediction with a neighbour.
    if len(motion)!=len(shots):
        raise ValueError("特徴量と打球数が不一致")
    for r,vec in zip(shots,motion):
        r["examples"]=[]
        if r["shot"]==1:
            continue
        possible = [(float(vec @ v), ref) for ref,v in library if ref["side"]==r["side"] and
                    ref["match"]!=r["match"] and ref["code"] not in ("x","s","fx","bx")]
        for sim,ref in sorted(possible,key=lambda pair:-pair[0])[:3]:
            if sim>0:
                r["examples"].append(dict(id=ref["match"][:6]+" / P"+ref["id"],code=ref["code"],
                                          similarity=round(sim,3)))


def evidence(dest):
    refs=read(dest/"examples.json")
    vectors=np.load(dest/"examples.npy",allow_pickle=False)
    if len(refs)!=len(vectors):
        raise ValueError("確認事例数が不一致")
    return list(zip(refs,vectors))


def continuation(data, shots, stream):
    """Use source seconds only. Event reel frames are on a different timeline."""
    fps=float(Fraction(stream["avg_frame_rate"]))
    duration=float(stream["duration"])
    if not (0 < fps <= 240 and duration > 0):
        raise ValueError("続きの動画の時刻を確認してください")
    points={p["id"]:p for p in data["points"]}
    bounds={}
    for r in shots:
        p=points[r["point"]]
        times=p.get("contactsSec",p.get("contacts"))
        stop=p.get("stop")
        if stop is None:
            stop=p["sourceOutFrame"]/data["fps"]
        end=min(stop,times[-1]+2.8,duration)
        if not r["time"] < end or times[-1] >= end:
            raise ValueError("続きの動画と打点の時刻が合いません")
        following=times[r["shot"]] if r["shot"] < len(times) else None
        bounds[r["id"]]=dict(start=max(0,r["time"]-.4),end=end,following=following)
    return dict(fps=fps,bounds=bounds)


def build(dest, data, pred, patch=None, libraries=(), old=None, changes=None, *, save_examples=False):
    shots = read(dest/"shots.json")
    cfg=data.get('config',{})
    if not data.get('players') and cfg:
        data['players']={'b':cfg['me'],'r':cfg['opponent']}
    base = rows(data)
    if len(base)!=len(shots) or any(any(s[k]!=v for k,v in r.items()) for s,r in zip(shots,base)):
        raise ValueError("打点一覧が異なります")
    match = data.get("matchId") or digest(base)
    labels(pred,shots)
    for r in shots:
        annotate(r,None)
    source = digest(["attributes-v2",match,base,[(r["pred"],r["predicted"],r["priority"]) for r in shots]])
    clip=dest/"context.mp4"
    context=continuation(data,shots,probe(clip)) if clip.is_file() else None
    details = unpack(patch,source,shots)
    edits = {k:compact(v) for k,v in details.items()}
    points = {p["id"]:p for p in data["points"]}
    prior = {p["id"]:p for p in old["points"]} if old else {}
    corrected = {p["id"]:p["changes"]["shot"] for p in changes["patches"] if "shot" in p["changes"]} if changes else {}
    comparisons = []

    for i,r in enumerate(shots):
        p=points[r["point"]]
        j=r["shot"]
        r.update(match=match,middle=1<j<p["rally"],audit=not r["priority"] and j>1 and int(digest(r["id"]),16)%10==0,
                 outcome=p["result"][0] if j==p["rally"] else "continue")
        # Historical: initial shot was last contact, final F/P references penultimate.
        if old and j>1 and j==p["rally"]-int(p["result"][0] in "fp") and p["shot"] and not p["shotSupplement"]:
            if p["shotPlayer"]!=r["player"]:
                raise ValueError("打者の不一致")
            if p["id"] in corrected and corrected[p["id"]]!=p["shot"]:
                raise ValueError("修正データが不一致")
            o=prior[p["id"]]
            if (o["rally"]==j and o["server"]==p["server"] and o["last"]==r["player"]
                    and abs(o["contacts"][-1]-r["time"])<.15):
                comparisons.append(dict(id=r["id"],side=r["side"],before=o["shot"],after=r["pred"],
                                        reference=p["shot"],explicit=p["id"] in corrected))
    if libraries or save_examples:
        vectors=np.load(dest/"motion.npy",allow_pickle=False)
        attach_examples(shots,vectors,[ref for lib in libraries for ref in evidence(lib)])
    else:
        for r in shots:
            r["examples"]=[]
    for r in shots:
        annotate(r,details.get(r["id"]))
        r["review"]=edits.get(r["id"],"")
    if save_examples:
        indices=[i for i,r in enumerate(shots) if r["review"] not in ("","x","s","fx","bx")]
        examples=[dict(match=match,id=shots[i]["id"],side=shots[i]["side"],player=shots[i]["player"],
                       time=shots[i]["time"],code=shots[i]["review"],attributes=shots[i]["attributes"],
                       origin="review") for i in indices]
        save(dest/"examples.json",examples)
        np.save(dest/"examples.npy",vectors[indices])
    if old:
        save(dest/"comparison.json",comparisons)
        for side in ("near","far","all"):
            vals=[c for c in comparisons if side in ("all",c["side"])]
            print(side,len(vals),"old/new exact",*[sum(normalize(c[k])==c["reference"] for c in vals)
                    for k in ("before","after")],"edited",sum(c["explicit"] for c in vals))
    save(dest/"field-scores.json",scores(shots))
    with (dest/"review-fields.csv").open("w",encoding="utf-8-sig",newline="") as out:
        keys="id set game point shot time player side pred priority review middle outcome origin".split()
        keys+=list(FIELDS)+["courtX","courtY"]+[k+"Confidence" for k in KEYS]
        writer=csv.DictWriter(out,fieldnames=keys,extrasaction="ignore")
        writer.writeheader()
        for r in shots:
            attrs=r["attributes"]
            x,y=attrs["position"] or (None,None)
            writer.writerow({**r,**attrs,"courtX":x,"courtY":y,
                              **{k+"Confidence":v for k,v in r["confidence"].items()}})
    def batch_ids(name):
        file=dest/(name+".json")
        batch=read(file) if file.exists() else {}
        ids=batch.get("ids",[]) if batch.get("source")==source else []
        if (not isinstance(ids,list) or not all(isinstance(i,str) for i in ids)
                or len(set(ids))!=len(ids) or not set(ids).issubset(r["id"] for r in shots)):
            raise ValueError("追加確認の対象が不正です")
        return ids
    payload=dict(source=source,context=context,recheck=batch_ids("recheck"),focus=batch_ids("focus"),
                 players=data.get("players",{}),labels=LABELS,fields=FIELDS,
                 strokes=STROKES,kinds=KINDS,shots=shots,stamps=read(dest/"source-seconds.json"),
                 fps=float(Fraction(probe(dest/"events.mp4")["avg_frame_rate"])))
    save(dest/"readings.json",dict(version=2,source=source,shots=shots))
    html=(HOME/"review.html").read_text().replace("/*DATA*/",json.dumps(payload,ensure_ascii=False).replace("<",r"\u003c"))
    (dest/"index.html").write_text(html)
    print("examples",len(examples) if save_examples else 0,"priority",sum(r["priority"] for r in shots))
    for side in ("near","far"):
        for mid in (True,False):
            a=[s for s in shots if s["middle"]==mid and s["side"]==side and s["shot"]>1]
            print(side,"middle" if mid else "end",len(a),collections.Counter(s["pred"] for s in a))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("analysis",type=Path)
    parser.add_argument("dest",type=Path)
    parser.add_argument("--patch",type=Path)
    parser.add_argument("--save-examples",action="store_true")
    parser.add_argument("--library",action="append",default=[],type=Path)
    parser.add_argument("--prior-run",type=Path,help="Historical run with initial labels and explicit changes")
    args=parser.parse_args()
    old=read(args.prior_run/"確認用/analysis.json") if args.prior_run else None
    changes=read(args.prior_run/"work/final/changes.json") if args.prior_run else None
    build(args.dest,read(args.analysis),(args.dest/"labels.txt").read_text(),
          read(args.patch) if args.patch else None,args.library,old,changes,save_examples=args.save_examples)
