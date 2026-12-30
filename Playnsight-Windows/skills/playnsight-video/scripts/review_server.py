"""A temporary, single-edition Match Studio on the loopback interface."""
from contextlib import contextmanager
from local_io import locked_file
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import tempfile
import time
import threading

from footage import read, require

LIMIT = 4 * 1024 * 1024


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


def atomic(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


class Conflict(ValueError):
    pass


class Edition:
    def __init__(self, root, source):
        require(re.fullmatch('[0-9a-f]{24}', source), '確認版の番号が不正です')
        self.root, self.source = root, source
        self.work = root/'work'
        self.folder = self.work/('studio-'+source)
        require(self.folder.resolve() == self.folder, '作業場所を確認してください')
        self.current()
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.draft = self.folder/'draft.json'
        self.done = self.folder/'complete.json'

    def current(self):
        if read(self.root/'確認用/analysis.json')['source'] != self.source:
            raise Conflict('確認版が更新されています。新しい画面を開いてください。')
        if (self.root/'確定版').exists():
            raise Conflict('この試合はすでに確定しています。')

    @contextmanager
    def locked(self):
        # Also serialize tabs opened by different instances after a restart.
        with locked_file(self.folder/'lock'):
            self.current()
            require(not self.draft.is_symlink() and not self.done.is_symlink(), '保存先を確認してください')
            yield

    def state(self):
        state = read(self.draft) if self.draft.exists() else dict(revision=0, draft=None)
        if self.done.exists():
            from match import read_receipt
            _, packet = read_receipt(self.work, read(self.done)['receipt'])
            require(packet['source'] == self.source, '完了した確認版が一致しません')
            state['completed'] = packet['delivery']
            state['draft'] = packet
        return state

    def save(self, data, complete=False):
        from match import checked_review, receipt_name, DRAFT_FIELDS, rules
        with self.locked():
            if self.done.exists():
                if complete:
                    state = self.state()
                    if data.get('revision') == state['revision'] and data.get('delivery') == state['completed']:
                        return dict(completed=state['completed'])
                raise Conflict('確認は完了しています。再読み込みしてください。')
            state = self.state()
            revision = state['revision']
            # A lost response may have left the client exactly one revision behind.
            if (not complete and type(data.get('revision')) is int and revision > 0 and
                    data['revision'] == revision-1 and data.get('draft') == state['draft']):
                return dict(revision=revision)
            if type(data.get('revision')) is not int or data['revision'] != revision:
                raise Conflict('別の画面で保存されました。今の変更を下書きに書き出してから再読み込みしてください。')
            if not complete:
                draft = data['draft']
                rules.check_features(draft)
                require(set(draft)<=DRAFT_FIELDS and draft['source'] == self.source and draft.get('draft') is True and
                        isinstance(draft['patches'], list) and isinstance(draft['holds'], list)
                        and isinstance(draft['checked'], list), '下書きの形式が違います。')
                atomic(self.draft, encode(dict(revision=revision+1, draft=draft)))
                return dict(revision=revision+1)
            # Freeze only the revision already acknowledged by this server.
            draft = state['draft']
            require(draft and not draft['holds'] and draft['started'], '保留または録画日時を確認してください。')
            rules.check_features(draft)
            require(set(draft)<=DRAFT_FIELDS,'未対応の下書きです。元の編集環境で確認してください')
            packet = {k:draft[k] for k in ('source','started','selected','patches','invalid')}
            for key in ('format','sequence'):
                if key in draft:packet[key]=draft[key]
            packet.update(delivery=data['delivery'])
            require(packet['source'] == self.source, '別の確認版です。')
            checked_review(self.root, read(self.work/'source.json'), packet)
            raw = json.dumps(packet, ensure_ascii=False, indent=2, allow_nan=False).encode()
            require(len(raw) <= LIMIT, '修正が大きすぎます。下書きを書き出してください。')
            receipt = 'PS-'+hashlib.sha256(raw).hexdigest()[:24]
            target = self.work/receipt_name(receipt)
            if target.exists() or target.is_symlink():
                require(not target.is_symlink() and target.is_file() and target.read_bytes() == raw,
                        '保存済みの内容と違います。')
            else:
                atomic(target, raw)
            atomic(self.done, encode(dict(receipt=receipt)))
            return dict(completed=packet['delivery'])

    def submitted(self, meta):
        from match import read_receipt, receipt_name, checked_review, change_summary
        with self.locked():
            require(self.done.is_file(), 'まだ確認が完了していません。下書きは確定しません。')
            receipt = read(self.done)['receipt']
            _, packet = read_receipt(self.work, receipt)
            require(packet['source'] == self.source and 'delivery' in packet, '完了した確認版が一致しません')
            base, cfg, rows, score = checked_review(self.root, meta, packet)
            summary = dict(source=self.source, patch='work/'+receipt_name(receipt), receipt=receipt,
                           delivery=packet['delivery'], started=cfg['started'],
                           **change_summary(base,packet),
                           memo=[r['id'] for r in rows if r.get('memo')],
                           sets=score['sets'], totals=score['totals'])
            return packet, summary


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log the private URL or submitted data.

    def reply(self, status, body, mime='application/json', extra=()):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; media-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def route(self):
        s = self.server
        if self.headers.get_all('Host') != [s.host] or not self.path.startswith(s.prefix):
            return None
        return self.path[len(s.prefix):]

    def video(self):
        with self.server.video.open('rb') as f:
            size = os.fstat(f.fileno()).st_size
            first, last = 0, size-1
            partial = self.headers.get('Range')
            if partial:
                m = re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})', partial)
                if not m or not any(m.groups()):
                    return self.reply(416, b'')
                if not m[1]:
                    first = max(0, size-int(m[2]))
                else:
                    first = int(m[1])
                    if m[2]:
                        last = min(last, int(m[2]))
                if first > last:
                    return self.reply(416, b'', extra=[('Content-Range', f'bytes */{size}')])
            self.send_response(206 if partial else 200)
            if partial:
                self.send_header('Content-Range', f'bytes {first}-{last}/{size}')
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Cache-Control', 'no-store')
            remaining = last-first+1
            self.send_header('Content-Length', str(remaining))
            self.end_headers()
            if self.command == 'HEAD':
                return
            f.seek(first)
            while remaining:
                chunk = f.read(min(remaining, 256*1024))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_GET(self):
        s, route = self.server, self.route()
        if route not in s.routes:
            return self.reply(404, b'')
        s.last = time.monotonic()
        try:
            if route == 'proxy.mp4':
                s.edition.current()
                if s.video.is_symlink():
                    return self.reply(404, b'')
                return self.video()
            if route:
                file = s.folder/route
                if file.is_symlink() or not file.is_file():
                    return self.reply(404, b'')
                mime = 'text/plain; charset=utf-8' if route == 'match.txt' else 'application/octet-stream'
                return self.reply(200, file.read_bytes(), mime)
            html = s.html
            if s.edition:
                with s.edition.locked():
                    data = encode(s.edition.state()).replace(b'<', b'\\u003c')
                html = html.replace(b'/*LOCAL*/null', data, 1)
            self.reply(200, html, 'text/html; charset=utf-8')
        except (ConnectionError, TimeoutError):
            pass
        except (ValueError, OSError, KeyError, TypeError):
            self.reply(409, '確認版を開けません。Codexでこの試合の状態を確認してください。'.encode(), 'text/plain; charset=utf-8')

    do_HEAD = do_GET

    def do_POST(self):
        s, route = self.server, self.route()
        can_save=s.edition and route in ('draft','complete')
        can_issue=s.pending and route=='confirm-support'
        if (not (can_save or can_issue) or
                self.headers.get_all('Origin') != ['http://'+s.host] or
                self.headers.get_content_type() != 'application/json' or 'Transfer-Encoding' in self.headers):
            return self.reply(403, b'')
        length = self.headers.get('Content-Length','')
        if not re.fullmatch('[0-9]{1,8}',length) or int(length)>LIMIT:
            return self.reply(413, encode(dict(error='下書きが大きすぎます。控えを書き出してください。')))
        s.last = time.monotonic()
        try:
            data = json.loads(self.rfile.read(int(length)))
            require(isinstance(data, dict), '保存形式が違います。')
            if can_issue:
                result=s.confirm_support(data)
            else:
                result = s.edition.save(data, route == 'complete')
        except Conflict as e:
            return self.reply(409, encode(dict(error=str(e))))
        except OSError:
            return self.reply(400,encode(dict(error='保存できません。空き容量とドライブの接続を確認し、この画面を閉じずに再試行してください。')))
        except (ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError, RecursionError):
            return self.reply(400, encode(dict(error='保存できません。入力内容と試合フォルダを確認してください。')))
        self.reply(200, encode(result))


class Studio(ThreadingHTTPServer):
    def __init__(self, root, registration=False):
        self.edition = None
        self.pending = None
        self.prefix = '/'+secrets.token_urlsafe(24)+'/'
        if registration:
            self.folder = root/'確定版/登録用'
            self.routes = {'','match.txt','match.playnsight'}
            page = self.folder/'index.html'
            if not self.folder.exists():
                from match import PendingRegistration
                require(self.folder.resolve()==self.folder,'保存場所を確認してください')
                self.pending=PendingRegistration(self.folder.parent)
                self.issue_lock=threading.Lock()
                self.routes={''}
        else:
            self.folder = root/'確認用'
            source = read(self.folder/'analysis.json')['source']
            self.edition = Edition(root, source)
            self.video = self.folder/'proxy.mp4'
            require(self.video.is_file() and not self.video.is_symlink(), '確認用の動画がありません')
            self.routes = {'','proxy.mp4'}
            page = self.folder/'review-v2.html'
        require(self.folder.resolve()==self.folder and not page.is_symlink(), '保存場所を確認してください')
        self.html = self.pending.html if self.pending else page.read_bytes()
        if self.edition:
            require(b'/*LOCAL*/null' in self.html and encode(source) in self.html, '確認画面を再生成してください')
        super().__init__(('127.0.0.1',0), Handler)
        self.host = '127.0.0.1:'+str(self.server_port)
        self.url = 'http://'+self.host+self.prefix
        self.last = time.monotonic()
        self.timeout = 10

    def confirm_support(self, data):
        with self.issue_lock:
            if self.pending is None:
                raise Conflict('登録用データは作成済みです。再読み込みしてください。')
            try:
                self.pending.confirm(data)
                self.html=(self.folder/'index.html').read_bytes()
            except (ValueError, OSError, KeyError, TypeError, ImportError, subprocess.SubprocessError) as error:
                raise Conflict('試合の確定版は保存済みです。取り込み画面を開き直してください。') from error
            self.routes={'','match.txt','match.playnsight'}
            self.pending=None
            return dict(issued=True,registered=False)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(30)
        return sock, addr


def read_ready(child):
    if os.name != 'nt':
        return child.stdout.readline() if select.select([child.stdout], [], [], 15)[0] else b''
    # Windows select() accepts sockets only. Stop the child before closing a blocked pipe.
    import queue
    reply = queue.Queue()
    reader = threading.Thread(target=lambda: reply.put(child.stdout.readline()), daemon=True)
    reader.start()
    try:
        return reply.get(timeout=15)
    except queue.Empty:
        child.kill()
        child.wait()
        return b''


def launch(root, registration=False):
    """Return to the conversation after the local reader is listening."""
    child = subprocess.Popen([sys.executable, '-B', __file__, str(root),
                              'registration' if registration else 'review'],
                             start_new_session=os.name != 'nt',
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                             stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with child.stdout:
        line = read_ready(child)
    if not line:
        if child.poll() is None:
            child.terminate()
        raise ValueError('ローカル画面を起動できません。試合フォルダとローカル通信の許可を確認してください')
    ready = json.loads(line)
    try:
        if os.name == 'nt':
            os.startfile(ready['url'])
            ready['opened'] = True
        else:
            ready['opened'] = subprocess.run(['/usr/bin/open',ready['url']], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ready['opened'] = False
    print(json.dumps(ready, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    with Studio(Path(sys.argv[1]).resolve(), sys.argv[2]=='registration') as server:
        edition = server.edition
        ready=dict(url=server.url,source=edition.source if edition else None)
        if not edition:
            ready['status']='awaiting_support' if server.pending else 'issued'
            if server.pending:
                ready['transport']=server.pending.transport
        print(json.dumps(ready),flush=True)
        sys.stdout.close()
        while time.monotonic()-server.last < (7200 if edition else 1800):
            server.handle_request()
            if edition and ((edition.root/'確定版').exists() or
                            (edition.done.exists() and time.monotonic()-server.last > 300)):
                break
