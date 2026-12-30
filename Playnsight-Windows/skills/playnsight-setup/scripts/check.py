"""Offline verification with generated test data only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(runtime):
    from PIL import Image
    import numpy as np
    import qrcode
    skills = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(dir=runtime) as tmp:
        root = Path(tmp)
        img = root/'qr.png'
        qrcode.make('playnsight-test').save(img)
        with Image.open(img) as qr:
            if np.asarray(qr).min() == np.asarray(qr).max():
                raise ValueError('QR画像の確認に失敗しました')
        print('✓ 画像とQRコードの作成', flush=True)
        def call(*cmd):
            return subprocess.check_output(cmd, cwd=root, timeout=60)
        sample = root/'sample.mp4'
        call('ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
             'testsrc2=size=320x180:rate=24', '-f', 'lavfi', '-i',
             'anullsrc=r=24000:cl=mono', '-t', '2', '-c:v', 'libx264', '-c:a', 'aac', sample)
        meta = json.loads(call('ffprobe', '-v', 'error', '-show_streams', '-of', 'json', sample))
        if not {'h264', 'aac'} <= {x['codec_name'] for x in meta['streams']}:
            raise ValueError('映像と音声を確認できません')
        video = skills/'playnsight-video/scripts'
        run = root/'試験'
        for args in [('init',sample),('scan',)]:
            call(sys.executable, '-B', video/'footage.py', run, *args)
        if not (run/'確認用/proxy.mp4').stat().st_size:
            raise ValueError('確認動画を生成できません')
        print('✓ 映像と音声の読み込み・確認動画の作成', flush=True)
        sys.path.insert(0, str(video))
        import match
        from prepare import prepare
        sys.path.insert(0, str(skills/'playnsight-edit/scripts'))
        import timeline
        cfg = dict(me='A',opponent='B',games=4,mode='timed',tiebreak=True,
                   started='2026-01-01T10:00:00',evidence='synthetic')
        rows = [dict(id=1, near='b', server='b', winner='b', service=1, rally=1,
                     result='s',win_shot_type='s',start=0,end=1,stop=2)]
        result = match.replay(cfg,rows)
        data = match.v5(cfg,result['points'],'sample')
        _, info = prepare(data,1,'dev')
        edit = timeline.build(dict(status='confirmed',config=cfg,matchId='sample',**result),data)
        if result['invalid'] or info['totals'] != [1,0] or edit['frames'] != 120:
            raise ValueError('採点または編集表を確認できません')
        print('✓ 採点・登録用データ・編集表の作成')


if __name__ == '__main__':
    verify(Path(sys.argv[1]))
