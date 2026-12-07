"""USA Name Bot — standard-library-only, persistent unique generation."""
import csv
import getpass
import io
import json
import os
import random
import re
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parent
BULK = (10, 50, 100, 500, 1000)
LABEL = {'male': 'Male', 'female': 'Female', 'mixed': 'Mixed'}


def load_names(path=BASE / 'names_us.json'):
    data = json.loads(path.read_text(encoding='utf-8'))
    def clean(values):
        return sorted({v.casefold(): v for v in values if re.fullmatch(r'[A-Za-z]+', v)}.values())
    male, female, last = (clean(data[k]) for k in ('male', 'female', 'last'))
    if not all((male, female, last)):
        raise ValueError('Name database is empty.')
    return {'male': male, 'female': female, 'mixed': clean(male + female)}, last


class Exhausted(Exception):
    pass


class NameStore:
    def __init__(self, path, pools, last):
        self.pools, self.last = pools, last
        self.db = sqlite3.connect(str(path), timeout=15)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS used_names (
                first TEXT COLLATE NOCASE NOT NULL,
                last TEXT COLLATE NOCASE NOT NULL,
                PRIMARY KEY(first, last));
            CREATE INDEX IF NOT EXISTS used_last ON used_names(last, first);
            CREATE TABLE IF NOT EXISTS last_bulk (
                chat_id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL,
                names TEXT NOT NULL, category TEXT NOT NULL);
        ''')

    def _choose(self, category, first=None, last=None, exclude=None):
        firsts = [first] if first is not None else self.pools[category]
        lasts = [last] if last is not None else self.last
        # Fast random draws while the pool is mostly unused.
        def reserve(a, b):
            if a.casefold() == b.casefold() or (exclude and (a.casefold(), b.casefold()) == exclude):
                return False
            return self.db.execute('INSERT OR IGNORE INTO used_names VALUES (?,?)', (a, b)).rowcount == 1
        if last is not None:
            used = {r[0].casefold() for r in self.db.execute('SELECT first FROM used_names WHERE last=?', (last,))}
            options = [a for a in firsts if a.casefold() not in used and a.casefold() != last.casefold() and (a.casefold(), last.casefold()) != exclude]
            if options:
                a = random.choice(options)
                if reserve(a, last):
                    return a, last
            raise Exhausted
        for _ in range(24):
            a, b = random.choice(firsts), random.choice(lasts)
            if reserve(a, b):
                return a, b
        # Exhaustive fallback: never return a duplicate, even near depletion.
        for a in random.sample(firsts, len(firsts)):
            used = {r[0].casefold() for r in self.db.execute('SELECT last FROM used_names WHERE first=?', (a,))}
            options = [b for b in lasts if b.casefold() not in used and a.casefold() != b.casefold() and (a.casefold(), b.casefold()) != exclude]
            if options:
                b = random.choice(options)
                if reserve(a, b):
                    return a, b
        raise Exhausted

    def generate(self, category, count=1, first=None, last=None, exclude=None, chat_id=None):
        # One transaction per request: all or nothing, including bulk batches.
        self.db.execute('BEGIN IMMEDIATE')
        try:
            batch = [self._choose(category, first, last, exclude) for _ in range(count)]
            batch_id = None
            if chat_id is not None:
                batch_id = uuid.uuid4().hex[:12]
                self.db.execute('INSERT OR REPLACE INTO last_bulk VALUES (?,?,?,?)', (chat_id, batch_id, json.dumps(batch), category))
            self.db.commit()
            return batch, batch_id
        except BaseException:
            self.db.rollback()
            raise

    def latest(self, chat_id):
        row = self.db.execute('SELECT batch_id,names,category FROM last_bulk WHERE chat_id=?', (chat_id,)).fetchone()
        return (row[0], json.loads(row[1]), row[2]) if row else None


def button(text, data):
    return {'text': text, 'callback_data': data}


def copy(text, value):
    return {'text': text, 'copy_text': {'text': value}}


def screen(text, rows):
    return {'text': text, 'reply_markup': {'inline_keyboard': rows}}


def category_menu():
    return screen('USA Name Generator\nChoose a name category:', [
        [button('Male Name', 'name:male')],
        [button('Female Name', 'name:female')],
        [button('Bulk Generate', 'bulkmenu')],
    ])


def bulk_menu():
    return screen('Bulk Generate — choose a category:', [
        [button('Male Names', 'bulk:male'), button('Female Names', 'bulk:female')],
        [button('Main Menu', 'menu')],
    ])


def quantity_menu(category):
    return screen(f'Bulk {LABEL[category]} Names\nChoose quantity. TXT and CSV files will both be sent.', [
        [button(f'{n} names', f'batch:{category}:{n}') for n in BULK[:2]],
        [button(f'{n} names', f'batch:{category}:{n}') for n in BULK[2:4]],
        [button('1000 names', f'batch:{category}:1000')],
        [button('Resend last bulk', 'lastbulk'), button('Back', 'bulkmenu')],
        [button('Main Menu', 'menu')],
    ])


def name_card(category, first, last):
    full = f'{first} {last}'
    return screen(full, [
        [copy('Copy full name', full)],
        [copy('Copy first', first), copy('Copy last', last)],
        [copy('Split copy (Windows helper)', f'USNAME|{first}|{last}')],
        [button('New First', f'first:{category}'), button('New Last', f'last:{category}')],
        [button('New name', f'name:{category}')],
        [button('Bulk Generate', f'bulk:{category}')],
        [button('Change category', 'menu')],
    ])


def export_files(batch):
    txt = ('\r\n'.join(f'{a} {b}' for a, b in batch) + '\r\n').encode('utf-8')
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(['First Name', 'Last Name', 'Full Name'])
    writer.writerows((a, b, f'{a} {b}') for a, b in batch)
    return txt, out.getvalue().encode('utf-8-sig')


def send_bulk(api, chat_id, batch_id, batch, category):
    txt, csv_data = export_files(batch)
    stem = f'USA_{category}_{len(batch)}_{batch_id}'
    for suffix, content, mime in [('txt', txt, 'text/plain'), ('csv', csv_data, 'text/csv')]:
        api('sendDocument', chat_id=chat_id, caption=f'{len(batch)} {LABEL[category]} names — {suffix.upper()}',
            document=(stem + '.' + suffix, content, mime))


class APIError(Exception):
    def __init__(self, code, description='', retry_after=0):
        self.code, self.description, self.retry_after = code, description, retry_after
        super().__init__(f'Telegram error {code}: {description}')


def handle(update, api, store):
    query = update.get('callback_query')
    if query:
        try:
            api('answerCallbackQuery', callback_query_id=query['id'])
        except APIError as e:
            msg = e.description.lower()
            if e.code == 400 and ('query is too old' in msg or 'query id is invalid' in msg or 'query_id_invalid' in msg):
                return  # A stale click must not consume another name.
            raise
        message = query.get('message') or {}
        if not message.get('chat'):
            return
        chat = message['chat']['id']
        data = query.get('data', '')
    else:
        message = update.get('message') or {}
        parts = (message.get('text') or '').split()
        if not parts or not message.get('chat'):
            return
        chat = message['chat']['id']
        cmd = parts[0].split('@')[0].lower()
        data = {'/start': 'menu', '/name': 'menu', '/bulk': 'bulkmenu', '/lastbulk': 'lastbulk'}.get(cmd, '')
    def send(payload):
        api('sendMessage', chat_id=chat, **payload)
    if data == 'menu':
        send(category_menu())
        return
    if data == 'bulkmenu':
        send(bulk_menu())
        return
    if data == 'lastbulk':
        saved = store.latest(chat)
        if saved:
            send_bulk(api, chat, *saved)
        else:
            send(screen('No saved bulk batch yet.', [[button('Bulk Generate', 'bulkmenu')]]))
        return
    if data == 'new':  # pre-gender-update cards
        data = 'name:mixed'
    parts = data.split(':')
    if len(parts) < 2 or parts[1] not in LABEL:
        return
    action, category = parts[:2]
    if action == 'bulk' and len(parts) == 2:
        send(quantity_menu(category))
        return
    try:
        if action == 'batch' and len(parts) == 3 and parts[2] in {str(n) for n in BULK}:
            count = int(parts[2])
            batch, batch_id = store.generate(category, count, chat_id=chat)
            send_bulk(api, chat, batch_id, batch, category)
        elif action in ('name', 'first', 'last') and len(parts) == 2:
            kw = {}
            if action != 'name':
                match = re.fullmatch(r'([A-Za-z]+) ([A-Za-z]+)', message.get('text') or '')
                if not match:
                    send(category_menu())
                    return
                a, b = match.groups()
                kw = {'last': b} if action == 'first' else {'first': a}
                kw['exclude'] = (a.casefold(), b.casefold())
            batch, _ = store.generate(category, **kw)
            send(name_card(category, *batch[0]))
    except Exhausted:
        text = ('Not enough unused names for this batch. Try a smaller quantity or another category.' if action == 'batch' else
                'No unused combination remains for this selection. Try New name or another category.')
        send(screen(text, [[button('New name', f'name:{category}')], [button('Bulk Generate', f'bulk:{category}')], [button('Main Menu', 'menu')]]))


def multipart(params, document):
    boundary = uuid.uuid4().hex
    chunks = []
    for key, val in params.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{val}\r\n'.encode('utf-8'))
    name, content, mime = document
    chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode('ascii'), content, f'\r\n--{boundary}--\r\n'.encode('ascii')])
    return b''.join(chunks), f'multipart/form-data; boundary={boundary}'


def make_api(token):
    def api(method, **params):
        document = params.pop('document', None)
        payload = {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in params.items()}
        body, content_type = multipart(payload, document) if document else (urlencode(payload).encode(), 'application/x-www-form-urlencoded')
        request = Request(f'https://api.telegram.org/bot{token}/{method}', data=body, headers={'Content-Type': content_type})
        try:
            with urlopen(request, timeout=45 if method in ('getUpdates', 'sendDocument') else 20) as response:
                data = json.load(response)
        except HTTPError as e:
            try:
                data = json.load(e)
            except (ValueError, OSError):
                data = {}
            raise APIError(e.code, data.get('description', ''), data.get('parameters', {}).get('retry_after', 0)) from None
        if not data.get('ok'):
            raise APIError(data.get('error_code', 500), data.get('description', ''), data.get('parameters', {}).get('retry_after', 0))
        return data['result']
    return api


def get_token():
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    if not token and os.environ.get('RAILWAY_ENVIRONMENT_ID'):
        raise SystemExit('Set TELEGRAM_BOT_TOKEN in Railway Variables.')
    if not token:
        try:
            import tkinter as tk
            from tkinter.simpledialog import askstring
            root = tk.Tk()
            root.withdraw()
            token = (askstring('Telegram bot', 'Paste the full BotFather token, then click OK.', show='*', parent=root) or '').strip()
            root.destroy()
        except Exception:
            token = getpass.getpass('BotFather token (hidden): ').strip()
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+', token):
        raise SystemExit('Token format incorrect. Copy the full token from BotFather and restart.')
    return token


def history_path():
    mount = os.environ.get('RAILWAY_VOLUME_MOUNT_PATH', '').strip()
    if os.environ.get('RAILWAY_ENVIRONMENT_ID') and (not mount or not Path(mount).is_dir()):
        raise SystemExit('Attach a persistent Railway Volume at /data before starting.')
    return (Path(mount) if mount else BASE) / 'name_history.sqlite3'


def main():
    token = get_token()
    pools, last = load_names()
    store = NameStore(history_path(), pools, last)
    api = make_api(token)
    offset, verified, interrupted, delay = 0, False, False, 4
    print('Connecting to Telegram...', flush=True)
    try:
        while True:
            try:
                if not verified:
                    bot = api('getMe')
                    if api('getWebhookInfo').get('url'):
                        raise SystemExit('Webhook active. Disable it before using polling.')
                    print(f"Connected to @{bot['username']}. Open this bot and send /start.", flush=True)
                    verified = True
                updates = api('getUpdates', offset=offset, timeout=25, allowed_updates=['message', 'callback_query'])
                if interrupted:
                    print('Connection restored.', flush=True)
                    interrupted = False
                delay = 4
                for update in updates:
                    # Do not automatically replay an ambiguous outgoing send.
                    offset = max(offset, update['update_id'] + 1)
                    try:
                        handle(update, api, store)
                    except APIError as e:
                        if e.code not in (400, 403):
                            raise
                        print(f'Chat action rejected ({e.code}): {e.description.replace(token, "[hidden]")}', flush=True)
            except APIError as e:
                if e.code in (401, 404, 409):
                    raise SystemExit(f'Telegram error {e.code}. Check token, webhook and duplicate bot instances.')
                if e.code == 429:
                    wait = max(1, e.retry_after or 5)
                    print(f'Telegram rate limit. Retrying in {wait}s.', flush=True)
                    time.sleep(wait)
                    continue
                if not interrupted:
                    print(f'Telegram error {e.code}. Reconnecting automatically...', flush=True)
                interrupted = True
                time.sleep(delay)
                delay = min(delay * 2, 60)
            except (URLError, TimeoutError, ConnectionError, OSError, json.JSONDecodeError):
                if not interrupted:
                    print('Connection interrupted. Reconnecting automatically...', flush=True)
                interrupted = True
                time.sleep(delay)
                delay = min(delay * 2, 60)
    finally:
        store.db.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nBot stopped.')
