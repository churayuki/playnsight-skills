"""Validate and normalize confirmed score data and a point-by-point cut list."""
from datetime import datetime
import argparse
import hashlib
import json
import math
from pathlib import Path


def require(test, reason):
    if not test:
        raise ValueError(reason)


def build(data, backup, fps=60):
    require(backup.get("version")==5 and len(backup["matches"])==1, "v5は1試合分が必要です")
    m=backup["matches"][0]
    require(m["completed_at"],"未確定です")
    old="frames" in data and "players" in data
    require(data.get("status","confirmed" if old else None)=="confirmed" and not data.get("invalid"),"未確定です")
    if old:
        fps=data["fps"]
        players=data["players"]
    else:
        # Older confirmed timelines carried the TB flag only in the paired v5.
        c={"tiebreak":m["tiebreak"], **data["config"]}
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'playnsight-video/scripts'))
        from match import inputs, replay
        recording=inputs(c,data["points"])
        players=recording["names"]
        require(all(m[key]==value for key,value in recording["rules"].items()) and
                recording["first"]==m["first_server_id"] and m.get("champion_events",[])==c.get("champion_events",[]),
                "試合設定が異なります")
        progress=replay(c,data["points"])
        require(not progress["invalid"],"採点に矛盾があります")
        for row,verified in zip(data["points"],progress["points"]):
            require(all(row[k]==verified[k] for k in ("set","game","before","after","dp","tiebreak","gameWon")),
                    "ゲーム境界が異なります")
        require(datetime.fromisoformat(m["started_at"])==datetime.fromisoformat(c["started"]),"開始日時の不一致")
    require(list(players.values())[:2]==[m["p1_name"],m["p2_name"]],"選手と並び順を確認してください")
    require(fps in (24,25,30,50,60),"整数の編集fpsを指定してください")
    require(len(m["points"])==len(data["points"])>0,"ポイント数の不一致")
    if data.get("matchId"):
        require(m["id"]==data["matchId"],"試合IDの不一致")
    roles=dict(zip(players,"br")) if old else {k:k for k in players}
    if len(players)>2:
        require(list(players.items())==[(p["player_id"],p["player_name"]) for p in m["participants"]],"参加者の不一致")
    points=[]
    cursor=previous=0
    for i,(row,score) in enumerate(zip(data["points"],m["points"]),1):
        p=row.copy()
        require(p["id"]==score["pt"]==i and p["result"][:1]==score["score_type"]
                and roles[p["server"]]==score["server"] and p["winner"] in roles
                and (p["winner"]==p["server"])==(score["scorer"]=="s")
                and p["service"]==score["service"] and p["rally"]==score["rally"],f"#{i} 採点データの不一致")
        if not old:
            require(p["dp"]==score["dp"] and all(p.get(k,"")==score[k] for k in
                    ("win_shot_type","course","error_type","ue_reason")) and
                    score["receiver"]==p.get("receiver","r" if p["server"]=="b" else "b"),"ポイント詳細の不一致")
            a,b=round(p["start"]*fps),round(p["stop"]*fps)
            # Never reveal the result before the decision. If there is no
            # post-roll, the next point begins with the updated score.
            switch=cursor+math.ceil(p["end"]*fps-1e-9)-a
            p.update(sourceInFrame=a,sourceOutFrame=b,inFrame=cursor,outFrame=cursor+b-a,
                     scoreSwitchFrame=min(switch,cursor+b-a))
        a,b=p["sourceInFrame"],p["sourceOutFrame"]
        require(all(type(p[k]) is int for k in ("sourceInFrame","sourceOutFrame","inFrame","outFrame","scoreSwitchFrame"))
                and previous<=a<b and p["inFrame"]==cursor<=p["scoreSwitchFrame"]<=p["outFrame"]==cursor+b-a,
                f"#{i} 編集時刻の不一致")
        require(not old or p["scoreSwitchFrame"] < p["outFrame"], f"#{i} 旧版の切替時刻が範囲外です")
        require(p.get("near") in (None,"") or p["near"] in roles,f"#{i} 手前選手のIDが不正です")
        p["score_type"]=score["score_type"]
        for k in ("gamesBefore","gamesAfter"):
            if isinstance(p.get(k),list):
                p[k]="-".join(map(str,p[k]))
        cursor,previous=p["outFrame"],b
        points.append(p)
    require(not old or cursor==data["frames"],"本編長の不一致")
    return dict(format="playnsight-edit-1",status="confirmed",matchId=m["id"],started=m["started_at"],
                source=data.get("source"),fps=fps,frames=cursor,players=players,pointCount=len(points),points=points)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ("analysis","v5","output"):
        ap.add_argument(arg,type=Path)
    ap.add_argument("--fps",type=int,default=60)
    a=ap.parse_args()
    def read(p):
        return json.loads(p.read_text(encoding="utf-8-sig"))
    result=build(read(a.analysis),read(a.v5),a.fps)
    result["v5Sha256"]=hashlib.sha256(a.v5.read_bytes()).hexdigest()
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(a.output,len(result["points"]),result["frames"])

