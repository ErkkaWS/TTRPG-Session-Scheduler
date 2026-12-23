"""Bot login (Firebase Email/Password) against a local fake Firebase. No internet, no dependencies.

Run from the repo root:   python3 -m unittest discover -s tests -v
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))   # never use a proxy for localhost

BOT_UID = 'BOT_UID'
BOT_EMAIL, BOT_PASSWORD = 'bot@example.com', 'correct-horse-battery-staple'
TOKEN = 'tok.' + 'x' * 20


def load_check():
    spec = importlib.util.spec_from_file_location('check', os.path.join(ROOT, 'check.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FakeFirebase:
    """Identity endpoint + a Realtime Database that only serves requests carrying the bot's token."""

    def __init__(self, tree, require_auth=True):
        self.tree, self.require_auth = tree, require_auth
        self.log = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.log.append(('signin', req.get('email')))
                if parse_qs(urlparse(self.path).query).get('key') != ['TESTKEY']:
                    return self._json(400, {'error': {'message': 'API_KEY_INVALID'}})
                if req.get('email') != BOT_EMAIL:
                    return self._json(400, {'error': {'message': 'EMAIL_NOT_FOUND'}})
                if req.get('password') != BOT_PASSWORD:
                    return self._json(400, {'error': {'message': 'INVALID_PASSWORD'}})
                self._json(200, {'idToken': TOKEN})

            def _db(self):
                url = urlparse(self.path)
                auth = parse_qs(url.query).get('auth', [None])[0]
                outer.log.append((self.command, url.path, bool(auth)))
                if outer.require_auth and auth != TOKEN:
                    return None, self._json(401, {'error': 'Permission denied'})
                return url.path.strip('/').removesuffix('.json'), True

            def do_GET(self):
                path, ok = self._db()
                if path is None:
                    return
                node = outer.tree
                for part in [p for p in path.split('/') if p]:
                    node = node.get(part) if isinstance(node, dict) else None
                self._json(200, node)

            def do_PUT(self):
                path, ok = self._db()
                if path is None:
                    return
                value = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                parts = path.split('/')
                node = outer.tree
                for part in parts[:-1]:
                    node = node.setdefault(part, {})
                if value is None:
                    node.pop(parts[-1], None)
                else:
                    node[parts[-1]] = value
                self._json(200, value)

        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class BotLoginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.fakes = []

    def tearDown(self):
        for f in self.fakes:
            f.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, tree=None, require_auth=True, creds=True, password=BOT_PASSWORD):
        fake = FakeFirebase(tree if tree is not None else {'data': {}, 'meta': {}}, require_auth)
        self.fakes.append(fake)
        c = load_check()
        c.FIREBASE_URL = fake.url
        c.IDENTITY_URL = fake.url + '/identity'
        c.FIREBASE_API_KEY = 'TESTKEY'
        c.FIREBASE_BOT_EMAIL = BOT_EMAIL if creds else None
        c.FIREBASE_BOT_PASSWORD = password if creds else None
        c.STATE_PATH = os.path.join(self.tmp, 'state.json')
        c.SNAPSHOT_PATH = os.path.join(self.tmp, 'snap.json')
        c.MAINTENANCE_FILE = os.path.join(self.tmp, 'maintenance')
        c.BACKUP_DIR = os.path.join(self.tmp, 'backups')
        return c, fake

    def test_signs_in_once_and_sends_token_on_every_request(self):
        c, fake = self.start({'data': {'2999-01-01': {'A': 'free'}}, 'meta': {'x': 1}})
        c.get_json('')
        c.get_json('meta/x')
        c.put_json('meta/last_reminder_time', 123)
        self.assertEqual(sum(1 for x in fake.log if x[0] == 'signin'), 1)
        db_calls = [x for x in fake.log if x[0] in ('GET', 'PUT')]
        self.assertEqual(len(db_calls), 3)
        self.assertTrue(all(x[2] for x in db_calls), 'every database request carries ?auth=')
        self.assertEqual(fake.tree['meta']['last_reminder_time'], 123)

    def test_without_credentials_it_still_works_with_open_rules(self):
        c, fake = self.start(require_auth=False, creds=False)
        c.get_json('')
        self.assertFalse(any(x[0] == 'signin' for x in fake.log))
        self.assertTrue(all(x[2] is False for x in fake.log))

    def test_rules_rejecting_the_bot_give_a_clear_error(self):
        c, _ = self.start(creds=False)            # login required but no credentials set
        with self.assertRaises(RuntimeError) as cm:
            c.get_json('')
        self.assertIn('Firebase rejected the request (401)', str(cm.exception))

    def test_wrong_password_is_reported_without_leaking_it(self):
        c, _ = self.start(password='wrong-password-123')
        with self.assertRaises(RuntimeError) as cm:
            c.get_json('')
        self.assertIn('INVALID_PASSWORD', str(cm.exception))
        self.assertNotIn('wrong-password-123', str(cm.exception))

    def test_unknown_email_and_bad_api_key(self):
        c, _ = self.start()
        c.FIREBASE_BOT_EMAIL = 'someone@else.example'
        with self.assertRaises(RuntimeError) as cm:
            c.get_json('')
        self.assertIn('EMAIL_NOT_FOUND', str(cm.exception))
        c, _ = self.start()
        c.FIREBASE_API_KEY = 'WRONG'
        with self.assertRaises(RuntimeError) as cm:
            c.get_json('')
        self.assertIn('API_KEY_INVALID', str(cm.exception))

    def test_backups_are_private_files(self):
        c, _ = self.start({'data': {}, 'meta': {}, 'players': {'U1': {'name': 'Ann', 'email': 'ann@example.com'}}})
        c.take_backup('weekly')
        f = os.path.join(c.BACKUP_DIR, os.listdir(c.BACKUP_DIR)[0])
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)

    def test_login_branches_are_known_to_the_anomaly_check(self):
        c, _ = self.start()
        for branch in ('guest_invites', 'players', 'nicknames', 'admins', 'bots', 'known_names', 'guest_marks', 'settings'):
            self.assertIn(branch, c.KNOWN_BRANCHES)

    def test_full_run_with_login_leaves_access_data_alone(self):
        tree = {'data': {'2999-01-01': {n: 'free' for n in 'ABCDEF'}}, 'announced': {},
                'meta': {'last_editor': 'A', 'last_edit_time': 1, 'editors': {'A': True}},
                'players': {'U1': {'name': 'A', 'email': 'a@example.com'}}, 'nicknames': {'A': 'U1'},
                'known_names': {'a': 'A'}, 'guest_invites': {}, 'guest_marks': {'U9': {'2999-01-01': 'free'}},
                'settings': {'closed': True}, 'admins': {'ADM': True}, 'bots': {BOT_UID: True}}
        c, fake = self.start(tree)
        import time
        tree['meta']['last_edit_time'] = int(time.time() * 1000) - 30 * 60000
        c.send_webhook = lambda url, content, channel='schedule': True
        c.SCHEDULE_WEBHOOK = c.ANNOUNCE_WEBHOOK = 'x'
        before = {k: json.dumps(tree[k], sort_keys=True) for k in ('players', 'nicknames', 'known_names', 'guest_marks', 'settings', 'admins', 'bots')}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            c.main()
        out = buf.getvalue()
        self.assertNotIn('ANOMALY', out)
        self.assertNotIn(TOKEN, out)
        self.assertTrue(tree['announced']['2999-01-01'])
        for k, v in before.items():
            self.assertEqual(json.dumps(tree[k], sort_keys=True), v, f'{k} must not be touched by the bot')


if __name__ == '__main__':
    unittest.main()
