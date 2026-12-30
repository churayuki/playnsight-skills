"""Prepare a fresh blind review or re-open a frozen one with v2 corrections."""
import argparse
from pathlib import Path
from lab import read,save
from report import build
from verify import freeze,evaluate,digest

def prepare(analysis,folder,patch=None,dest=None,tracks=None,save_examples=False):
    if save_examples and (patch is None or not (folder/'motion.npy').is_file()):
        raise ValueError('比較用の保存には回答と、事前に保存した特徴量が必要です')
    data=read(analysis)
    labels=(folder/'labels.txt').read_text()
    if data.get('invalid'):
        raise ValueError('ポイントの矛盾を先に解消してください')
    if not data.get('players'):
        config=data['config']
        data['players']={'b':config['me'],'r':config['opponent']}
    if patch is None:
        if any((folder/f).exists() for f in ('frozen.json','readings.json','focus.json')):
            raise FileExistsError('初回用の新しい出力先を指定してください')
        build(folder,data,labels)
        raw=read(folder/'readings.json')
        raw['players']=data['players']
        save(folder/'readings.json',raw)
        freeze(folder/'readings.json',folder)
        build(folder,data,labels)
        print(folder/'index.html','#focus')
    else:
        if dest is None:raise ValueError('集計用の新規フォルダが必要です')
        obj=read(folder/'frozen.json')['data']
        if obj['replay']:raise ValueError('過去データはverify.pyで別集計してください')
        # Validate the current trial without rewriting the first review or its answers.
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=folder) as tmp:
            staging=Path(tmp)
            for name in ('shots.json','events.mp4','source-seconds.json','context.mp4'):
                path=folder/name
                if path.exists():(staging/name).symlink_to(path.resolve())
            build(staging,data,labels)
            current=read(staging/'readings.json')
            if current['source']!=obj['source'] or len(current['shots'])!=len(obj['shots']) or any(
                    any(a.get(f)!=v for f,v in b.items())for a,b in zip(current['shots'],obj['shots'])):
                raise ValueError('回答前の予測、打点または試合が異なります')
        evaluate(folder,patch,dest,tracks)
        # A separate, navigable copy of the reviewed values.
        for name in ('shots.json','events.mp4','source-seconds.json','context.mp4'):
            path=folder/name
            if path.exists():(dest/name).symlink_to(path.resolve())
        if save_examples:
            (dest/'motion.npy').symlink_to((folder/'motion.npy').resolve())
        build(dest,data,labels,read(patch),save_examples=save_examples)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('analysis',type=Path)
    parser.add_argument('folder',type=Path)
    for opt in ('patch','dest','tracks'):parser.add_argument('--'+opt,type=Path)
    parser.add_argument("--save-examples",action="store_true")
    prepare(**vars(parser.parse_args()))
