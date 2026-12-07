import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import bot


class BotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'test.sqlite3'
        self.pools, self.last = bot.load_names()
        self.store = bot.NameStore(self.path, self.pools, self.last)
        self.calls = []

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def api(self, method, **kw):
        self.calls.append((method, kw))

    def click(self, data, text=''):
        bot.handle({'callback_query': {'id': 'test', 'data': data, 'message': {'chat': {'id': 1}, 'text': text}}}, self.api, self.store)

    def test_generation_and_restart(self):
        a, _ = self.store.generate('male', 1000)
        b, _ = self.store.generate('female', 1000)
        self.store.db.close()
        self.store = bot.NameStore(self.path, self.pools, self.last)
        c, _ = self.store.generate('mixed', 1000)
        self.assertEqual(len(set(a+b+c)), 3000)
        self.assertTrue(all(x in self.pools['male'] for x, y in a))
        self.assertTrue(all(x in self.pools['female'] for x, y in b))
        self.assertTrue(all(x != y for x, y in a+b+c))

    def test_buttons_and_copy(self):
        self.click('menu')
        self.assertIn('Male Name', str(self.calls[-1]))
        self.click('name:male')
        card = self.calls[-1][1]
        a, b = card['text'].split()
        rows = card['reply_markup']['inline_keyboard']
        self.assertEqual(rows[2][0]['copy_text']['text'], f'USNAME|{a}|{b}')
        self.assertEqual(rows[0][0]['copy_text']['text'], f'{a} {b}')
        self.assertEqual(rows[1][0]['copy_text']['text'], a)
        self.assertEqual(rows[1][1]['copy_text']['text'], b)
        self.click('first:male', card['text'])
        c, d = self.calls[-1][1]['text'].split()
        self.assertEqual(b, d)
        self.assertNotEqual(a, c)
        self.click('last:male', f'{c} {d}')
        e, f = self.calls[-1][1]['text'].split()
        self.assertEqual(c, e)
        self.assertNotEqual(d, f)
        self.click('new')
        self.assertEqual(self.calls[-1][0], 'sendMessage')

    def test_bulk_export_and_resend(self):
        for n in bot.BULK:
            self.click(f'batch:female:{n}')
            txt, csv_doc = [c[1]['document'] for c in self.calls[-2:]]
            lines = txt[1].decode().splitlines()
            rows = list(csv.DictReader(io.StringIO(csv_doc[1].decode('utf-8-sig'))))
            self.assertEqual(len(set(lines)), n)
            self.assertEqual(lines, [r['Full Name'] for r in rows])
            self.assertTrue(all(r['First Name']+' '+r['Last Name']==r['Full Name'] for r in rows))
        self.store.db.close()
        self.store = bot.NameStore(self.path, self.pools, self.last)
        self.click('lastbulk')
        self.assertEqual([c[1]['document'] for c in self.calls[-2:]], [txt,csv_doc])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM used_names').fetchone()[0], sum(bot.BULK))

    def test_exhaustion_and_rollback(self):
        self.store.db.close()
        self.store = bot.NameStore(self.path, {'male':['A','B'],'female':['A'],'mixed':['A','B']}, ['A','C'])
        with self.assertRaises(bot.Exhausted):
            self.store.generate('male',4)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM used_names').fetchone()[0], 0)
        names,_ = self.store.generate('male',3)
        self.assertEqual(set(names), {('A','C'),('B','A'),('B','C')})
        with self.assertRaises(bot.Exhausted):
            self.store.generate('female')
        with self.assertRaises(bot.Exhausted):
            self.store.generate('male',first='A')
        with self.assertRaises(bot.Exhausted):
            self.store.generate('male',last='C')

    def test_stale_callback(self):
        def stale(*a, **k):
            raise bot.APIError(400, 'Bad Request: query is too old and response timeout expired or query ID is invalid')
        bot.handle({'callback_query':{'id':'old','data':'name:male','message':{'chat':{'id':1}}}},stale,self.store)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM used_names').fetchone()[0],0)

    def test_multipart(self):
        body, ct=bot.multipart({'chat_id':1},('names.txt',b'John Doe\r\n','text/plain'))
        boundary=ct.split('boundary=')[1].encode()
        self.assertIn(b'filename="names.txt"',body)
        self.assertIn(b'John Doe\r\n',body)
        self.assertTrue(body.endswith(b'--'+boundary+b'--\r\n'))

    def test_reconnect(self):
        from urllib.error import URLError
        from contextlib import redirect_stdout
        from unittest.mock import MagicMock
        calls = iter([{'username':'mock_bot'},{'url':''},URLError('offline'),URLError('offline'),[],KeyboardInterrupt()])
        def api(*args,**kw):
            r=next(calls)
            if isinstance(r,BaseException): raise r
            return r
        out=io.StringIO()
        with patch.object(bot,'BASE',Path(self.tmp.name)), patch.object(bot,'get_token',return_value='123:fake'), patch.object(bot,'make_api',return_value=api), patch.object(bot.time,'sleep') as sleep, redirect_stdout(out):
            with self.assertRaises(KeyboardInterrupt): bot.main()
        self.assertEqual(out.getvalue().count('Connection interrupted.'),1)
        self.assertIn('Connection restored.',out.getvalue())
        self.assertEqual([x.args[0] for x in sleep.call_args_list],[4,8])

if __name__ == '__main__':
    unittest.main(verbosity=2)
