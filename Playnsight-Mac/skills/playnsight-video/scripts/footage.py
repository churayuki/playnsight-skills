"""Local footage helpers. No upload, no access to an account or score key."""
import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path


def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def write(p, d):
    with tempfile.TemporaryDirectory(dir=p.parent) as stage:
        temp = Path(stage)/'data'
        temp.write_text(json.dumps(d, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        temp.replace(p)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def ff(*args):
    return sp.check_output(['ffmpeg', '-nostdin', '-v', 'error', *map(str, args)])


def probe(path):
    raw = json.loads(sp.check_output(['ffprobe', '-v', 'error', '-show_format', '-show_streams',
                                      '-of', 'json', str(path)]))
    video = next(s for s in raw['streams'] if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic'))
    audio = next((s for s in raw['streams'] if s['codec_type']=='audio'), None)
    f = raw['format']
    duration = float(f.get('duration', video.get('duration',0)))
    require(math.isfinite(duration) and duration > 0, '動画の長さを取得できません')
    h = hashlib.sha256()
    with path.open('rb') as file:
        for pos in (0, path.stat().st_size//2, path.stat().st_size-1048576):
            file.seek(max(0,pos))
            h.update(file.read(1048576))
    return dict(path=str(path), size=path.stat().st_size, sampleHash=h.hexdigest(), duration=duration,
                videoIndex=video['index'], audio=bool(audio), startPTS=f.get('start_time'),
                width=video['width'], height=video['height'], fps=video.get('avg_frame_rate'),
                nominal=video.get('r_frame_rate'), rotation=next((i['rotation'] for i in video.get('side_data_list',[]) if 'rotation' in i),0),
                creation=f.get('tags',{}).get('creation_time'))


def check(root):
    meta = read(root/'work/source.json')
    try:
        path = Path(meta['path'])
        require(path.is_absolute() and path.is_file(),'元動画がありません')
        current = probe(path)
    except (OSError, sp.CalledProcessError, StopIteration, KeyError, ValueError) as error:
        raise ValueError('元動画を読み取れません。ドライブを接続し直すか、移動した元動画を指定してください。') from error
    require(current==meta, '元動画のサイズや識別情報が一致しません。最初に選んだ動画を確認してください。')
    return meta


def relink(root, video):
    # Source identity does not depend on the path. Keep the original
    # review edition and every correction when only the location changed.
    source = root/'work/source.json'
    old = read(source)
    path = video.resolve(strict=True)
    require(path.is_file() and not source.is_symlink(), '動画または試合フォルダを確認してください')
    current = probe(path)
    require(current == dict(old, path=str(path)),
            '最初に選んだ元動画と一致しません。保存先は変更していません。')
    if current != old:
        require(read(source) == old, '別の画面で変更されました。もう一度確認してください。')
        write(source, current)


def validate_mask(meta, mask):
    if mask is None:
        return
    require(isinstance(mask,str) and re.fullmatch(r'[0-9]+:[0-9]+:[0-9]+:[0-9]+', mask),
            '黒塗りの位置と大きさを確認してください')
    x,y,w,h = map(int,mask.split(':'))
    width,height = meta['width'],meta['height']
    require(meta['rotation'] % 90 == 0, '回転角度を確認してください')
    if meta['rotation'] % 180:
        width,height = height,width
    require(w>0 and h>0 and x+w<=width and y+h<=height,
            '黒塗りが画面からはみ出しています。回転後の映像内に指定してください')


def frames(meta, start, end, fps, width, mask=None):
    from PIL import Image
    # fps samples the original timestamps, including variable-rate sources.
    vf = ('drawbox='+mask+':color=black:t=fill,' if mask else '')+f'fps={fps},scale={width}:-2'
    data = ff('-ss',start,'-i',meta['path'],'-t',end-start,'-map',f"0:{meta['videoIndex']}",
              '-vf',vf,'-c:v','mjpeg','-q:v','3','-f','image2pipe','-')
    import io
    result=[]
    for part in data.split(b'\xff\xd9'):
        if part:
            result.append(Image.open(io.BytesIO(part+b'\xff\xd9')).convert('RGB'))
    require(result,'指定区間にフレームがありません')
    return result


def panel(meta, folder, t, stop, fps, width, mask=None, sound=True, track=False):
    from PIL import Image,ImageDraw
    require(0<=t<stop<=meta['duration']+.001 and 0<fps<=120 and (stop-t)*fps<=240 and 160<=width<=1280,
            '区間・幅を確認してください（1回240枚まで）')
    folder.mkdir(parents=True,exist_ok=True)
    samples=frames(meta,t,stop,fps,width,mask)
    w,h=samples[0].size
    if track:
        import numpy as np
        dots=[]
        for i in range(1,len(samples)-1):
            prev,cur,nxt=[np.asarray(im,dtype=np.int16) for im in samples[i-1:i+2]]
            r,g,b=cur.transpose(2,0,1)
            # Moving yellow-green highlights. Keep multiple candidates, do not
            # join gaps or infer a bounce / winner from the brightest pixel.
            motion=np.minimum(np.max(abs(prev-cur),axis=2),np.max(abs(nxt-cur),axis=2))
            val=np.where((motion>20)&(g>110)&(r>88)&(g>b+20)&(r>b+8),motion+g-b,0)
            picks=[]
            for _ in range(8):
                y,x=np.unravel_index(val.argmax(),val.shape)
                if val[y,x]==0: break
                picks.append([int(x),int(y)])
                val[max(0,y-9):y+10,max(0,x-9):x+10]=0
            dots.append([round(t+i/fps,4),picks])
        write(folder/'ball-candidates.json',dict(width=w,height=h,secondsXY=dots))
    cols=3 if w<=640 else 2
    for base in range(0,len(samples),cols*4):
        part=samples[base:base+cols*4]
        page=Image.new('RGB',(cols*w,math.ceil(len(part)/cols)*(h+20)),'#102532')
        draw=ImageDraw.Draw(page)
        for i,frame in enumerate(part):
            x,y=i%cols*w,i//cols*(h+20)
            page.paste(frame,(x,y))
            draw.text((x+6,y+h+2),f'{t+(base+i)/fps:.3f} s',fill='white')
        page.save(folder/f'{base:03}.jpg',quality=91)
    if sound and meta['audio']:
        ff('-y','-ss',t,'-i',meta['path'],'-t',stop-t,'-vn','-ac',1,'-ar',24000,folder/'sound.wav')


def init(root,args,*,show_path=True):
    src=args.video.resolve(strict=True)
    meta=probe(src)
    require(not root.exists(), '作業フォルダは新しい場所を指定してください')
    validate_mask(meta,args.mask)
    root.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent,prefix='.init-') as stage:
        pending=Path(stage)/'run'
        report=initialize(pending,args,meta,src)
        require(not root.exists(),'同じ試合フォルダが使用中です')
        pending.rename(root)
    if not show_path:
        report.pop('path', None)
    print(json.dumps(report,ensure_ascii=False))


def initialize(root,args,meta,src):
    folder=root/'work'
    folder.mkdir(parents=True)
    write(folder/'source.json',meta)
    write(folder/'input-policy.json',dict(mask=args.mask,muted=args.mute))
    duration=meta['duration']
    settings=dict(me=args.me, opponent=args.opponent, games=args.games,mode=args.mode,
                  started=args.started, evidence='',mask=args.mask, muted=args.mute)
    options=read(args.rules) if args.rules else {}
    spec=read(Path(__file__).resolve().parents[2]/'playnsight-import/scripts/rules.json')
    allowed=set(spec['fields']) | {'participants','first_server_id','retirement_winner_id','tb_at',
            'manualEndConfirmed','endConfirmed','champion_events','revision','gameTransitions','contactNotes'}
    require(isinstance(options,dict) and not set(options)-allowed,'未対応の設定名があります。v5のキーを確認してください')
    settings.update(options)
    if args.mode not in ('tb','champion'):
        settings.setdefault('tiebreak',None)
    write(folder/'match.json',settings)
    write(folder/'points.json',[])
    offsets=[]
    for idx,frac in enumerate((.04,.5,.94)):
        t=max(0,min(duration-3,duration*frac))
        panel(meta,folder/f'check-{idx}',t,min(duration,t+3),4,480,args.mask,not args.mute)
        stamps=json.loads(sp.check_output(['ffprobe','-v','error','-select_streams',str(meta['videoIndex']),
            '-read_intervals',f'{t}%+#90','-show_frames','-show_entries','frame=best_effort_timestamp_time',
            '-of','json',str(src)]))['frames']
        seq=[float(x['best_effort_timestamp_time']) for x in stamps if 'best_effort_timestamp_time' in x]
        offsets.extend(round((b-a)*1000,2) for a,b in zip(seq,seq[1:]) if b>a)
    report=dict(**meta,freeGB=round(shutil.disk_usage(root).free/1e9,1),
                sampledFrameMs=[min(offsets),max(offsets)] if offsets else [],
                variableObserved=bool(offsets and max(offsets)-min(offsets)>.2))
    write(folder/'probe.json',report)
    return report


def scan(root,meta,cfg):
    import numpy as np
    folder=root/'work'
    review=root/'確認用'
    review.mkdir(exist_ok=True)
    target=review/'proxy.mp4'
    policy=dict(mask=cfg.get('mask'),muted=bool(cfg.get('muted')),sampleHash=meta['sampleHash'])
    validate_mask(meta,policy['mask'])
    require(not target.is_symlink(),'確認動画の保存場所を確認してください')
    if target.exists():
        require(read(folder/'proxy-settings.json')==policy,'プロキシの条件が違います。別作業領域で開始してください')
        existing=probe(target)
        require(abs(existing['duration']-meta['duration'])<.25 and not (policy['muted'] and existing['audio']),
                '確認動画が不完全か消音条件と異なります。元動画から再作成してください。')
    else:
        mask=cfg.get('mask')
        vf=('drawbox='+mask+':color=black:t=fill,' if mask else '')+"scale='trunc(min(960,iw)/2)*2':-2,fps=24,setsar=1"
        sound=['-map','0:a:0?','-af','aresample=async=1:first_pts=0','-c:a','aac','-b:a','80k'] if not cfg.get('muted') else ['-an']
        with tempfile.TemporaryDirectory(dir=review,prefix='.proxy-') as stage:
            temp=Path(stage)/'proxy.mp4'
            ff('-y','-i',meta['path'],'-map',f"0:{meta['videoIndex']}",*sound,'-vf',vf,
               '-pix_fmt','yuv420p','-c:v','libx264','-crf',25,'-preset','veryfast','-g',48,
               '-movflags','+faststart',temp)
            require(abs(probe(temp)['duration']-meta['duration'])<.25,'プロキシの長さが一致しません')
            write(folder/'proxy-settings.json',policy)
            temp.replace(target)
    # Bounded chunks keep a long match out of RAM. Candidate times are
    # absolute seconds; even quiet intervals remain visible in the motion trace.
    overview=folder/'overview'
    overview.mkdir(exist_ok=True)
    # Each page covers one minute. Include the last partial minute.
    from PIL import Image, ImageDraw
    for start in range(0,math.ceil(meta['duration']),60):
        page=overview/f'{start:06}.jpg'
        if page.is_file():continue
        raw=ff('-ss',start,'-i',target,'-t',60,'-vf',
               'fps=1/2:start_time=0:round=up,scale=288:162:force_original_aspect_ratio=decrease,pad=288:162:(ow-iw)/2:(oh-ih)/2',
               '-an','-pix_fmt','rgb24','-f','rawvideo','-')
        if not raw:continue
        tiles=np.frombuffer(raw,dtype=np.uint8).reshape(-1,162,288,3)
        canvas=Image.new('RGB',(1440,180*6),'#112e33')
        draw=ImageDraw.Draw(canvas)
        for n,tile in enumerate(tiles[:30]):
            x=n%5*288
            y=n//5*180
            canvas.paste(Image.fromarray(tile),(x,y))
            draw.text((x+4,y+163),str(start+2*n)+'s',fill='white')
        with tempfile.TemporaryDirectory(dir=overview) as stage:
            pending=Path(stage)/page.name
            canvas.save(pending,quality=86)
            pending.replace(page)
    motion=[]; hits=[]
    for start in range(0,math.ceil(meta['duration']),120):
        duration=min(120,meta['duration']-start)
        if duration<.05:break
        raw=ff('-ss',start,'-i',target,'-t',duration,'-vf','fps=5,scale=160:90,format=gray','-an','-f','rawvideo','-')
        arr=np.frombuffer(raw,dtype=np.uint8).reshape(-1,90,160)
        activity=(abs(np.diff(arr.astype(np.int16),axis=0))>16).mean((1,2))
        motion.extend([round(start+(i+1)/5,2),round(float(v),5)] for i,v in enumerate(activity))
        if not meta['audio'] or cfg.get('muted'):continue
        raw=ff('-ss',start,'-i',target,'-t',duration,'-vn','-ac',1,'-ar',16000,'-f','s16le','-')
        x=np.frombuffer(raw,dtype='<i2').astype(float)
        if len(x)<1600:continue
        a=np.diff(x,prepend=0)
        power=np.sqrt(1+(a[:len(a)//160*160].reshape(-1,160)**2).mean(1))
        # 'same' returns the larger input length when the tail is shorter
        # than 450 ms. Keep the same centered window for every chunk.
        smooth=np.convolve(power,np.ones(45)/45,mode='full')[22:22+len(power)]
        level=power/(smooth+1)
        peaks=np.where((level>2.35)&(power>np.percentile(power,65)))[0]
        for i in peaks:
            t=round(start+i*.01,3)
            if i<5 or i>=len(power)-5:continue
            if hits and t-hits[-1][0]<.24:
                if hits[-1][1]>=level[i]:continue
                hits.pop()
            hits.append([t,round(float(level[i]),2)])
    groups=[]
    for t,_ in hits:
        if not groups or t-groups[-1][-1]>2.6:groups.append([])
        groups[-1].append(t)
    write(folder/'signals.json',dict(motion=motion,peaks=hits))
    runs=[dict(start=max(0,round(g[0]-2.7,3)),stop=min(meta['duration'],round(g[-1]+2.4,3)),sounds=g) for g in groups]
    write(folder/'windows.json',runs)
    # Motion is a separate recall pass. It also works when audio is unavailable.
    active=[]
    if motion:
        threshold=max(.001,float(np.percentile([v for _,v in motion],70)))
        for t,v in motion:
            if v<threshold:continue
            if not active or t-active[-1][-1]>1.8:active.append([])
            active[-1].append(t)
    movement=[
        dict(start=max(0,round(g[0]-2.7,3)),stop=min(meta['duration'],round(g[-1]+2.4,3)))
        for g in active if len(g)>=3]
    write(folder/'motion-windows.json',movement)
    sound=('音声トラックなし' if not meta['audio'] else
           '音声解析オフ' if cfg.get('muted') else f'音のピーク {len(hits)}件')
    print(f'候補区間　音声 {len(runs)}件（{sound}）／ 映像の動き {len(movement)}件')
    print('音声と映像の候補は重なることがあります。合計せず、候補のない区間も映像で確認してから採点してください。')


def parse_args(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    sub=parser.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('init')
    p.add_argument('video',type=Path)
    for field in ['me','opponent','started']:
        p.add_argument('--'+field)
    p.add_argument('--rules',type=Path,help='Explicit rule fields from the v5 contract')
    p.add_argument('--games',type=int,choices=[4,6,8])
    p.add_argument('--mode',choices=['timed','set','tb','champion'])
    p.add_argument('--mask',type=lambda s: s if re.fullmatch(r'\d+:\d+:\d+:\d+',s) else parser.error('mask x:y:w:h'))
    p.add_argument('--mute',action='store_true')
    sub.add_parser('relink').add_argument('video',type=Path,nargs='?')
    sub.add_parser('scan')
    p=sub.add_parser('view')
    p.add_argument('start',type=float)
    p.add_argument('stop',type=float)
    p.add_argument('--fps',type=float,default=3)
    p.add_argument('--width',type=int,default=480)
    p.add_argument('--ball',action='store_true')
    return parser.parse_args(argv)


def main():
    a=parse_args()
    root=a.root.resolve()
    if a.cmd=='init':
        init(root,a)
    elif a.cmd=='relink':
        if a.video is None:
            from pick import choose
            a.video=choose()
        relink(root,a.video)
        print('同じ元動画を確認しました。保存済みの試合から再開できます。')
    else:
        m=check(root)
        c=read(root/'work/match.json')
        policy=read(root/'work/input-policy.json')
        require(c.get('mask')==policy['mask'] and c.get('muted') is policy['muted']
                and (policy['mask'] is None or re.fullmatch(r'\d+:\d+:\d+:\d+',policy['mask'])),
                'マスク・音声の扱いは別の作業領域で変更してください')
        validate_mask(m,c.get('mask'))
        if a.cmd=='scan':scan(root,m,c)
        else:
            folder=root/'work/views'/f'{a.start}-{a.stop}-{a.fps}-{a.width}'
            panel(m,folder,a.start,a.stop,a.fps,a.width,c.get('mask'),not c.get('muted'),a.ball)
            print(folder)


if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,TypeError) as error:
        sys.exit(f'処理を中止しました。{error}')
    except (OSError,StopIteration,sp.SubprocessError):
        sys.exit('動画を処理できません。ドライブの接続・空き容量・動画の形式を確認してください。途中の解析は同じ試合から再開できます。')
