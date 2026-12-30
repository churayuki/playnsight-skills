"""Render a sparse, frame-timed score track from an already verified replay."""
from functools import lru_cache
from pathlib import Path
import os
import re

from PIL import Image, ImageDraw, ImageFont
from timeline import require


def states(edit, report, rules, aliases=None):
    players = edit['players']
    require(list(players) == ['b', 'r'], 'チャンピオンゲームのスコア表示は未対応です。スコアなしで出力できます。')
    names = list(aliases or players.values())
    require(len(names) == 2 and all(n and n == n.strip() and len(n) <= 60 and not
            re.search(r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]', n) for n in names),
            '動画の表示名を確認してください')
    solo = rules['scoring_format'] == 'tiebreakOnly'
    wins = [0, 0]
    events = []

    def add(frame, games, score, label):
        if frame >= p['outFrame']:
            return
        state = dict(names=names, server=p['server'], sets=None if solo else wins.copy(),
                     games=None if solo else games, score=score, label=label)
        if not events or events[-1]['board'] != state:
            events.append(dict(frame=frame, board=state))

    for p in edit['points']:
        tb = p['tiebreak']
        games = list(map(int, p['gamesAfter'].split('-')))
        add(p['inFrame'], list(map(int, p['gamesBefore'].split('-'))), p['before'].split('-'),
            'TB' if tb else 'DP' if p['dp'] else 'PT')
        score = p['after'].split('-')
        if p['gameWon']:
            if tb:
                score = report['tiebreaks'][str(p['set'])]
            else:
                score = [0, 0]
            if not solo and (tb or (max(games) >= rules['games_per_set'] and
                    (not rules['win_by_two'] or abs(games[0]-games[1]) >= 2))):
                wins[games.index(max(games))] += 1
        add(p['scoreSwitchFrame'], games, score, 'TB' if tb else 'PT')
    require(events and events[0]['frame'] == 0, 'スコア表示の開始時刻を確認してください')
    return events


@lru_cache(maxsize=12)
def font(size):
    if os.name == 'nt':
        folder = Path(os.environ['SystemRoot'])/'Fonts'
        paths = [str(folder/name) for name in ('meiryob.ttc','YuGothB.ttc','msgothic.ttc','arialbd.ttf')]
    else:
        paths = ['/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc', 'DejaVuSans-Bold.ttf']
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    raise ValueError('スコア表示用のフォントを読み込めません')


@lru_cache(maxsize=1)
def logo():
    with Image.open(Path(__file__).resolve().parents[1]/'assets/logo_appbar.png') as im:
        return im.convert('RGBA').resize((232, 54), Image.Resampling.LANCZOS)


def draw(board, width, height):
    # Double-size artwork keeps edges and small Japanese labels legible after scaling.
    solo = board['sets'] is None
    w = 610 if solo else 830
    im = Image.new('RGBA', (w, 250))
    pen = ImageDraw.Draw(im)
    pen.rounded_rectangle((0, 0, w-1, 249), radius=23, fill='#092933f5')
    pen.rounded_rectangle((0, 0, w-1, 69), radius=23, fill='#f1faf8')
    pen.rectangle((0, 35, w-1, 69), fill='#f1faf8')
    im.alpha_composite(logo(), (23, 8))
    pen.line((20, 159, w-20, 159), fill='#456068', width=2)

    def text(x, y, value, size, color, anchor='mm'):
        pen.text((x, y), str(value), font=font(size), fill=color, anchor=anchor)

    for i, name in enumerate(board['names']):
        y = 114+90*i
        if board['server'] == 'br'[i]:
            pen.ellipse((24, y-12, 48, y+12), fill='#e1fb79')
        if font(44).getlength(name) > 385:
            while name and font(44).getlength(name+'…') > 385:
                name = name[:-1]
            name += '…'
        text(70, y, name, 44, 'white', 'lm')
    columns = [] if solo else [(500, 'SET', 'sets'), (610, 'GM', 'games')]
    for x, title, key in columns+[(w-88, board['label'], 'score')]:
        text(x, 35, title, 31, '#16474c')
        for i, value in enumerate(board[key]):
            size = 54 if key == 'score' else 47
            while font(size).getlength(str(value)) > (150 if key == 'score' else 104):
                size -= 2
            text(x, 114+90*i, value, size, '#8df4cf' if key == 'score' else 'white')
    scale = min(max(min(width/3840, height/2160), .22), width/1700, height/660)
    return im.resize(tuple(max(2, 2*round(d*scale/2)) for d in im.size), Image.Resampling.LANCZOS)


def track(folder, edit, width, height):
    # Specify the PNG time base explicitly (the demuxer otherwise defaults to 25 fps).
    lines = ['ffconcat version 1.0']
    events, fps = edit['scoreboard'], edit['fps']
    for n, event in enumerate(events):
        filename = f'board{n}.png'
        draw(event['board'], width, height).save(folder/filename)
        stop = events[n+1]['frame'] if n+1 < len(events) else edit['frames']
        duration = round(stop*1_000_000/fps)-round(event['frame']*1_000_000/fps)
        lines.extend([f'file {filename}', f'option framerate {fps}', f'duration {duration}us'])
    (folder/'score.ffconcat').write_text('\n'.join(lines)+'\n', encoding='ascii')
