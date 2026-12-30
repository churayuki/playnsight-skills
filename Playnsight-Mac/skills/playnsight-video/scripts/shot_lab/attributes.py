"""Independent shot fields. Preserve raw observations and legacy review IDs."""
import math
from lab import REVIEW_CODES

FIELDS = {
    "hand": ("打球側", {"f":"フォア","b":"バック"}),
    "stroke": ("打ち方", {"spin":"スピン","slice":"スライス","volley":"ボレー","smash":"スマッシュ"}),
    "kind": ("ショットの種類", {"normal":"通常","approach":"アプローチ","drop":"ドロップ","lob":"ロブ"}),
    "bounce": ("打つ前のバウンド", {"yes":"あり","no":"なし","immediate":"直後"}),
}
KEYS = (*FIELDS, "position")
STROKES = {"":"spin","s":"slice","v":"volley"}
KINDS = {"a":"approach","d":"drop","l":"lob"}


def decode(code):
    """A single old code does not establish the bounce, position or a special shot's swing."""
    values = dict.fromkeys(KEYS)
    if code == "s":
        values["stroke"] = "serve"
    elif code == "sm":
        values.update(stroke="smash", kind="normal")
    elif code.startswith(("f","b")):
        values["hand"] = code[0]
        if code not in ("fx","bx"):
            suffix = REVIEW_CODES.get(code,code)[1:]
            values.update(stroke=STROKES.get(suffix), kind=KINDS.get(suffix,"normal"))
    return values





def compact(values):
    """Single-code projection for the existing shot list only. Never discard fields in storage."""
    hand,stroke,kind = (values[k] for k in ("hand","stroke","kind"))
    if stroke == "serve":
        return "s"
    if stroke == "smash":
        return "sm"
    if hand:
        for suffix,value in KINDS.items():
            if kind == value:
                return hand+suffix
        for suffix,value in STROKES.items():
            if stroke == value:
                return hand+suffix
        return hand+"x"
    return "x"


def check(values, serve):
    if not isinstance(values,dict) or set(values)!=set(KEYS):
        raise ValueError("ショット項目が不足または不正です")
    for name,(_,options) in FIELDS.items():
        v=values[name]
        if serve:
            if v is not None and not (name=="stroke" and v=="serve"):
                raise ValueError("サーブの項目を確認してください")
        elif v is not None and (not isinstance(v,str) or v not in options):
            raise ValueError(f"{name} が不正です")
    pos=values["position"]
    # Relative to the hitter's half court. The diagram allows space outside the lines.
    if pos is not None and (not isinstance(pos,list) or len(pos)!=2 or
            any(type(n) not in (float,int) or not math.isfinite(n) for n in pos) or
            abs(pos[0])>1.6 or not 0<=pos[1]<=1.4):
        raise ValueError("打球位置が不正です")


def unpack(patch, source, shots):
    if patch is None:
        return {}
    if not isinstance(patch,dict) or patch.get("source")!=source or patch.get("version")!=2:
        raise ValueError("試合または分類の版が不一致です")
    details=patch.get("details")
    if not isinstance(details,dict):
        raise ValueError("修正データの形式が不正です")
    by_id={r["id"]:r for r in shots}
    for k,value in details.items():
        if k not in by_id:
            raise ValueError("打球IDが不正です")
        check(value,by_id[k]["shot"]==1)
    return details


def annotate(row, reviewed):
    predicted=decode(row["pred"])
    # Optional independent predictions from evidence, never inferred from the crop centre.
    extra=row.get("predictedFields",{})
    predicted.update(extra)
    check(predicted,row["shot"]==1)
    status="review" if reviewed is not None else "prediction"
    effective=reviewed if reviewed is not None else predicted
    confidence={}
    for k,v in predicted.items():
        level=row.get("fieldConfidence",{}).get(k,"tentative" if row["priority"] else "unrated")
        if level not in ("tentative","unrated","high","medium","low"):
            raise ValueError("確信度が不正です")
        confidence[k]=level if v is not None else None
    row.update(predicted=predicted,confidence=confidence,attributes=effective,origin=status)


def scores(shots):
    result={}
    for k in FIELDS:
        confirmed=[s for s in shots if s["shot"]>1 and s["origin"]=="review"
                   and s["attributes"][k] is not None]
        comparable=[s for s in confirmed if s["predicted"][k] is not None]
        result[k]=dict(confirmed=len(confirmed),comparable=len(comparable),
                       matched=sum(s["predicted"][k]==s["attributes"][k] for s in comparable))
    return result
