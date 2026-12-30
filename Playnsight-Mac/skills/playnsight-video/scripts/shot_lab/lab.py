"""Offline, point-aligned shot review. Does not modify the scoring data."""
import argparse
import bisect
import collections
import csv
import hashlib
import json
import math
import re
import subprocess as sp
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HOME = Path(__file__).resolve().parent
LABELS = dict(s="サーブ", f="フォアスピン", b="バックスピン",
              fs="フォアスライス", bs="バックスライス",
              fv="フォアボレー", bv="バックボレー", fd="フォアドロップ", bd="バックドロップ",
              fl="フォアロブ", bl="バックロブ", fa="フォアアプローチ", ba="バックアプローチ",
              sm="スマッシュ", x="判定困難")
# Keep the original readings and patch identity. Only the review choices are grouped.
REVIEW_CODES = dict(ft="f", ff="f", bt="b", bf="b", fx="x", bx="x")
SHOT_CODES = LABELS.keys() | REVIEW_CODES.keys()
WINDOW = .52


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=1))


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:24]


def probe(video):
    return json.loads(sp.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,duration,nb_frames",
        "-of", "json", str(video)]))["streams"][0]


def rows(data):
    players = sorted({p[k] for p in data["points"] for k in ("server", "winner", "near")})
    if len(players) != 2 or not all(players):
        raise ValueError("選手2名と手前側の選手を確認してください")
    result = []
    prev = -1
    for p in data["points"]:
        times = p.get("contactsSec", p.get("contacts", []))
        if len(times) != p["rally"]:
            raise ValueError(f"#{p['id']} 打数と打点の照合が必要です")
        for j, t in enumerate(times, 1):
            if not math.isfinite(t) or t <= prev or t < 0:
                raise ValueError("打点が不正です")
            prev = t
            player = p["server"] if j % 2 else players[1-players.index(p["server"])]
            # Do not expose past labels, scores or scoring decisions to the reader.
            result.append(dict(id=f"{p['id']}-{j}", point=p["id"], game=p["game"], set=p["set"],
                shot=j, time=t, player=player, side="near" if player == p["near"] else "far"))
    if not result or len({r["id"] for r in result}) != len(result):
        raise ValueError("打点なし、またはID重複")
    return result


def select(ts):
    if len(ts) == 1:
        return f"between(t,{ts[0]-WINDOW:.6f},{ts[0]+WINDOW:.6f})"
    k = len(ts)//2
    return f"if(lt(t,{(ts[k-1]+ts[k])/2:.6f}),{select(ts[:k])},{select(ts[k:])})"


def input_policy(folder):
    # Shot reviews are direct children of the match directory.
    work = folder.resolve().parent/'work'
    if not (work/'input-policy.json').is_file():
        raise ValueError('試合フォルダの直下で消音・黒塗りの設定を確認してください')
    policy = read(work/'input-policy.json')
    mask, muted = policy['mask'], policy['muted']
    if type(muted) is not bool or (mask is not None and
            (not isinstance(mask, str) or not re.fullmatch(r'[0-9]+:[0-9]+:[0-9]+:[0-9]+', mask))):
        raise ValueError('消音と黒塗りの設定を確認してください')
    if (work/'match.json').exists():
        cfg = read(work/'match.json')
        if cfg.get('mask') != mask or cfg.get('muted') is not muted:
            raise ValueError('消音と黒塗りの設定が一致しません')
    return (f'drawbox={mask}:color=black:t=fill,' if mask else ''), muted


def extract(video, shots, dest, hardware, *, context=False):
    mask, _ = input_policy(dest)
    dest.mkdir(parents=True, exist_ok=False)
    rate = probe(video)["r_frame_rate"]
    if not 1 <= Fraction(rate) <= 120:
        raise ValueError("公称fpsを確認してください")
    enc = ["-c:v","h264_videotoolbox","-b:v","34M"] if hardware else [
        "-c:v","libx264","-preset","veryfast","-crf","15"]
    vf = mask+"select='"+select([r["time"] for r in shots])+f"',showinfo=checksum=0,setpts=N/({rate})/TB"
    with (dest/"frames.log").open("w") as log:
        sp.run(["ffmpeg","-nostdin","-hide_banner",*(["-hwaccel","videotoolbox"] if hardware else []),
            "-t",str(shots[-1]["time"]+1),"-i",str(video),"-an","-vf",vf,"-pix_fmt","yuv420p","-fps_mode","passthrough",
            *enc,"-g","12","-video_track_timescale","60000","-movflags","+faststart",
            str(dest/"events.mp4")], stderr=log, check=True)
    if context:
        sp.run(["ffmpeg","-nostdin","-v","error","-n","-i",str(video),"-an","-vf",
                mask+"scale=1280:-2,fps=30","-c:v","libx264","-preset","veryfast","-crf","22",
                "-movflags","+faststart",str(dest/"context.mp4")], check=True)


def index(dest, shots):
    stream = probe(dest/"events.mp4")
    stamps = []
    with (dest/"frames.log").open() as log:
        for line in log:
            match = re.search(r" n:\s*(\d+) pts:\s*(-?\d+) pts_time:([\d.e+-]+)",line)
            if match:
                if int(match[1]) != len(stamps):
                    raise ValueError("フレームの連番が不正です")
                stamps.append(float(match[3]))
    if len(stamps) != int(stream["nb_frames"]) or any(b <= a for a,b in zip(stamps,stamps[1:])):
        raise ValueError("元映像と確認用の対応にずれがあります")
    for r in shots:
        t = r["time"]
        start = bisect.bisect_left(stamps,t-WINDOW-.00001)
        stop = bisect.bisect_right(stamps,t+WINDOW+.00001)
        hit = min(range(start,stop), key=lambda i: abs(stamps[i]-t))
        if abs(stamps[hit]-t) > .08:
            raise ValueError(f"{r['id']} 打点付近が欠落")
        r.update(start=start,stop=stop,hit=hit)
    save(dest/"source-seconds.json",stamps)
    return stream, stamps


def samples(dest, shots, stream, stamps):
    # Select real frames closest to the requested offsets, no temporal interpolation.
    requests = collections.defaultdict(list)
    for i,r in enumerate(shots):
        for j,offset in enumerate([-.34,-.18,-.08,0,.09,.19,.34]):
            k = min(range(r["start"],r["stop"]),key=lambda n:abs(stamps[n]-r["time"]-offset))
            requests[k].append((i,j))
    # Read selected frames in order without a large filter expression per input frame.
    w,h = stream["width"],stream["height"]
    import tempfile
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        def tree(a):
            if len(a)==1:
                return f"eq(n,{a[0]})"
            k=len(a)//2
            return f"if(lt(n,{a[k]}),{tree(a[:k])},{tree(a[k:])})"
        file = Path(tmp)/"filter"
        file.write_text("select='"+tree(sorted(requests))+"'")
        # FFmpeg 6 in the Mac bundle uses the older filter-file option.
        help_text = sp.check_output(["ffmpeg","-hide_banner","-h","full"],stderr=sp.STDOUT)
        flag = "-filter_script:v" if b"-filter_script " in help_text else "-/filter:v"
        cmd = ["ffmpeg","-nostdin","-v","error","-i",str(dest/"events.mp4"),flag,str(file),
            "-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","-"]
        batch = {}
        with sp.Popen(cmd,stdout=sp.PIPE) as proc:
            for k in sorted(requests):
                buf = proc.stdout.read(w*h*3)
                image = Image.frombytes("RGB",(w,h),buf)
                for i,j in requests[k]:
                    batch.setdefault(i,{})[j] = image
                    if len(batch[i])==7:
                        yield i, [batch[i][n] for n in range(7)]
                        del batch[i]
            if proc.stdout.read(1) or proc.wait() or batch:
                raise ValueError("フレーム取得に失敗しました")


def locate(images, side, box):
    # Fixed-camera proposal from dark moving foreground inside a user-defined court ROI.
    w,h = images[0].size
    x,y,r,b = [round(size*f) for size,f in zip((w,h,w,h),box)]
    down = 2 if w>=1440 else 1
    z = np.stack([np.asarray(im.crop((x,y,r,b)).convert("L"),dtype=np.int16)[::down,::down] for im in images])
    motion = np.clip(z.max(0)-z.min(0)-12,0,85)
    weights = np.clip(105-z[2:5].mean(0),0,80)*(motion+6)
    far = side=="far"
    width = int(w*(.024 if far else .085)/down)
    scores = np.convolve(weights.sum(0),np.ones(width),"same")
    pos = int(scores.argmax())
    center = x+pos*down
    size = round(w*(.102 if far else .335))
    top = max(0,min(h-size,(y+b-size)//2))
    left = max(0,min(w-size,center-size//2))
    return [left,top,size]


def sheets(dest, shots, stream, stamps, boxes, *, save_motion=False):
    vectors = []
    sheet = None
    for i,imgs in samples(dest,shots,stream,stamps):
        shot = shots[i]
        x,y,size = locate(imgs,shot["side"],boxes[shot["side"]])
        shot["crop"] = [x,y,size]
        cuts = [im.crop((x,y,x+size,y+size)) for im in imgs]
        if save_motion:
            a = np.stack([np.asarray(im.convert("L").resize((24,24)),dtype=float) for im in cuts])
            a -= a.mean(0)
            vectors.append(a.ravel()/max(1,np.linalg.norm(a)))
        if i%20==0:
            sheet = Image.new("RGB",(2*7*104,10*122),"#132735")
        left = (i%20//10)*7*104
        top = i%10*122
        ImageDraw.Draw(sheet).text((left+3,top),f"{i+1}  P{shot['id']}  {shot['player']} {shot['side']}", fill="white")
        for n,im in enumerate(cuts):
            sheet.paste(im.resize((103,103)),(left+104*n,top+17))
        if i%20==19 or i+1==len(shots):
            sheet.save(dest/f"sheet-{i//20:02}.jpg",quality=94)
            print("sheet",i//20,flush=True)
    if save_motion:
        np.save(dest/"motion.npy",np.array(vectors,dtype="float32"))
    save(dest/"shots.json",shots)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("analysis",type=Path)
    parser.add_argument("dest",type=Path)
    parser.add_argument("--video",type=Path)
    parser.add_argument("--hardware",action="store_true")
    parser.add_argument("--context",action="store_true",help="消音・黒塗りを維持した続き映像を用意")
    parser.add_argument("--save-motion",action="store_true",help="比較を希望した場合だけ打球の特徴量を保存")
    parser.add_argument("--near",nargs=4,type=float,default=[0,.54,1,.98])
    parser.add_argument("--far",nargs=4,type=float,default=[.295,.410,.682,.49])
    args = parser.parse_args()
    shots = rows(read(args.analysis))
    if args.video:
        extract(args.video,shots,args.dest,args.hardware,context=args.context)
    stream, stamps = index(args.dest,shots)
    sheets(args.dest,shots,stream,stamps,dict(near=args.near,far=args.far),save_motion=args.save_motion)


if __name__=="__main__":
    main()
