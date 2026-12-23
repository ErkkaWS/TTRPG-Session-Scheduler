"""Unit tests for check.py — no network, no dependencies.

Run from the repo root:   python3 -m unittest discover -s tests -v
"""
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('check', os.path.join(ROOT, 'check.py'))
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

H = 3600 * 1000
D = 24 * H


class FakeFirebase:
    """In-memory stand-in for the Realtime Database REST API."""

    def __init__(self, tree=None):
        self.tree = tree or {}

    def get(self, path):
        node = self.tree
        if path == '':
            return node or None
        for part in path.split('/'):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return None
        return node

    def put(self, path, value):
        parts = path.split('/')
        if value is None:
            # Like Firebase: deleting a node also removes parents that become empty
            chain = [self.tree]
            for part in parts[:-1]:
                if not isinstance(chain[-1], dict) or part not in chain[-1]:
                    return
                chain.append(chain[-1][part])
            chain[-1].pop(parts[-1], None)
            for i in range(len(parts) - 1, 0, -1):
                if not chain[i]:
                    chain[i - 1].pop(parts[i - 1], None)
            return
        node = self.tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value


class CheckTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for name, fname in (('STATE_PATH', 'state.json'), ('SNAPSHOT_PATH', 'snap.json'),
                            ('MAINTENANCE_FILE', 'maintenance'), ('BACKUP_DIR', 'backups')):
            setattr(check, name, os.path.join(self.tmp, fname))
        self.fb = FakeFirebase()
        self.sent = []          # (channel, first line of message)
        self.discord_ok = True
        check.get_json = self.fb.get
        check.put_json = self.fb.put
        check.SCHEDULE_WEBHOOK = 'https://discord.example/schedule'
        check.ANNOUNCE_WEBHOOK = 'https://discord.example/announce'

        def fake_send(url, content, channel='schedule'):
            if not self.discord_ok:
                return False
            self.sent.append((channel, content.split('\n')[0].strip('*')))
            return True
        check.send_webhook = fake_send
        self.now = int(time.time() * 1000)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_main(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            check.main()
        return buf.getvalue()

    def set_state(self, data=None, **meta):
        self.fb.tree = {'data': data or {}, 'meta': meta}


class HelperTests(CheckTestCase):
    def test_duration(self):
        self.assertEqual(check.duration(12 * 60000), '12 min')
        self.assertEqual(check.duration(5 * H + 12 * 60000), '5 h 12 min')
        self.assertEqual(check.duration(2 * D + 5 * H), '2 d 5 h')
        self.assertEqual(check.duration(-5), '0 min')

    def test_join_names(self):
        self.assertEqual(check.join_names([]), 'Someone')
        self.assertEqual(check.join_names(['Ann']), 'Ann')
        self.assertEqual(check.join_names(['Ann', 'Bo', 'Cy']), 'Ann, Bo and Cy')

    def test_analyse_days_skips_past_and_handles_arrays(self):
        data = {'2000-01-01': {'A': 'free'},
                '2999-01-01': {'A': 'free', 'B': 'busy'},
                '2999-01-02': [None, 'free', 'free']}   # Firebase array form
        days = {d['key']: d for d in check.analyse_days(data)}
        self.assertNotIn('2000-01-01', days)
        self.assertEqual((days['2999-01-01']['free'], days['2999-01-01']['busy']), (1, 1))
        self.assertEqual(days['2999-01-02']['free'], 2)

    def test_best_days_ignores_days_with_busy(self):
        days = [{'key': 'a', 'free': 5, 'busy': 1}, {'key': 'b', 'free': 4, 'busy': 0}, {'key': 'c', 'free': 3, 'busy': 0}]
        self.assertEqual([d['key'] for d in check.best_days(days, 4)], ['b'])


class RecapTests(CheckTestCase):
    def test_nothing_happens_without_edits(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_reminder_time=self.now - H)
        self.run_main()
        self.assertEqual(self.sent, [])

    def test_recap_waits_for_cooldown(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_edit_time=self.now - 5 * 60000,
                       last_editor='Ann', last_reminder_time=self.now - H)
        out = self.run_main()
        self.assertEqual(self.sent, [])
        self.assertIn('Recap goes out', out)

    def test_light_recap_names_everyone_and_resets_reminder_timer(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_edit_time=self.now - 20 * 60000, last_editor='Ann',
                       editors={'Ann': True, 'Bo': True, 'Cy': True}, last_reminder_time=self.now - 50 * H)
        self.run_main()
        self.assertEqual(self.sent, [('schedule', 'Ann, Bo and Cy made some updates, go check it out!')])
        meta = self.fb.tree['meta']
        self.assertEqual(meta['last_notified_edit_time'], meta['last_edit_time'])   # batch marked done
        self.assertNotIn('editors', meta)                                            # editor list cleared
        self.assertGreater(meta['last_reminder_time'], self.now - 60000)             # timer reset

    def test_recap_not_repeated(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_edit_time=self.now - 20 * 60000, last_editor='Ann',
                       last_reminder_time=self.now - H)
        self.run_main()
        self.run_main()
        self.assertEqual(len(self.sent), 1)

    def test_list_recap_with_candidates(self):
        data = {'2999-01-02': {n: 'free' for n in 'ABCD'}, '2999-01-03': {'A': 'free', 'B': 'busy'}}
        self.set_state(data, last_edit_time=self.now - 20 * 60000, last_editor='Ann', last_reminder_time=self.now - H)
        self.run_main()
        self.assertEqual(self.sent, [('schedule', 'Ann made some updates to the calendar!')])

    def test_session_found_announces_once_and_posts_short_message(self):
        data = {'2999-01-02': {n: 'free' for n in 'ABCDEF'}}
        self.set_state(data, last_edit_time=self.now - 20 * 60000, last_editor='Ann', last_reminder_time=self.now - H)
        self.run_main()
        self.assertEqual([c for c, _ in self.sent], ['announce', 'schedule'])
        self.assertTrue(self.fb.tree['announced']['2999-01-02'])
        # another edit batch that does not touch a 6-free day: the session date is found, so it stays quiet
        # (see test_session_and_quiet.py for the quiet-recap rules)
        self.sent.clear()
        self.fb.tree['meta'].update(last_edit_time=self.now - 25 * 60000)   # a new batch of edits
        self.run_main()
        self.assertEqual(self.sent, [])

    def test_failed_send_is_retried_not_lost(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_edit_time=self.now - 20 * 60000, last_editor='Ann',
                       last_reminder_time=self.now - H)
        self.discord_ok = False
        with self.assertRaises(RuntimeError):
            self.run_main()
        self.assertNotEqual(self.fb.tree['meta'].get('last_notified_edit_time'),
                            self.fb.tree['meta']['last_edit_time'])
        self.discord_ok = True
        self.run_main()
        self.assertEqual(len(self.sent), 1)


class ReminderTests(CheckTestCase):
    def test_reminder_after_three_quiet_days(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_edit_time=self.now - 4 * D,
                       last_notified_edit_time=self.now - 4 * D, last_reminder_time=self.now - 4 * D)
        self.run_main()
        self.assertEqual(self.sent[0][1], check.REMINDER_MESSAGE)

    def test_no_reminder_if_calendar_was_edited_recently(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_edit_time=self.now - 1 * D,
                       last_notified_edit_time=self.now - 1 * D, last_reminder_time=self.now - 4 * D)
        out = self.run_main()
        self.assertEqual(self.sent, [])
        self.assertIn('Next reminder in:', out)

    def test_no_reminder_if_any_message_was_sent_recently(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_edit_time=self.now - 4 * D,
                       last_notified_edit_time=self.now - 4 * D, last_reminder_time=self.now - 1 * D)
        self.run_main()
        self.assertEqual(self.sent, [])

    def test_reminders_pause_while_a_session_date_exists(self):
        data = {'2999-01-02': {n: 'free' for n in 'ABCDEF'}}
        self.set_state(data, last_edit_time=self.now - 4 * D, last_notified_edit_time=self.now - 4 * D,
                       last_reminder_time=self.now - 4 * D)
        out = self.run_main()
        self.assertEqual(self.sent, [])
        self.assertIn('Reminders paused', out)

    def test_quiet_period_after_a_session_then_reminders_resume(self):
        yesterday = time.strftime('%Y-%m-%d', time.gmtime(time.time() - 86400))
        long_ago = time.strftime('%Y-%m-%d', time.gmtime(time.time() - 5 * 86400))
        base = dict(last_edit_time=self.now - 9 * D, last_notified_edit_time=self.now - 9 * D, last_reminder_time=self.now - 9 * D)
        self.set_state({}, **base)
        self.fb.tree['announced'] = {yesterday: True}
        self.run_main()
        self.assertEqual(self.sent, [])
        self.fb.tree['announced'] = {long_ago: True}
        self.run_main()
        self.assertEqual(len(self.sent), 1)


class ChangeTrackingTests(CheckTestCase):
    def test_first_run_only_sets_baseline(self):
        self.set_state({'2999-01-01': {'A': 'free'}}, last_reminder_time=self.now - H)
        out = self.run_main()
        self.assertIn('Change tracking started', out)
        self.assertIsNotNone(check.load_snapshot())

    def test_logs_who_did_what(self):
        self.set_state({'2999-01-01': {'Ann': 'free', 'Bo': 'free'}}, last_reminder_time=self.now - H)
        self.run_main()
        self.fb.tree['data'] = {'2999-01-01': {'Ann': 'busy'}, '2999-01-02': {'Cy': 'free'}}
        out = self.run_main()
        self.assertIn('Ann changed free -> busy: 2999-01-01', out)
        self.assertIn('Bo removed their entry: 2999-01-01', out)
        self.assertIn('Cy marked free: 2999-01-02', out)

    def _baseline(self, data):
        self.set_state(data, last_reminder_time=self.now - H)
        self.run_main()

    def test_alert_when_several_players_lose_entries(self):
        self._baseline({f'2999-02-{d:02d}': {'A': 'free', 'B': 'free'} for d in range(1, 5)})
        self.fb.tree['data'] = {'2999-02-04': {'A': 'free'}}     # 7 of 8 entries gone, from 2 different names
        self.run_main()
        self.assertTrue(any('entries of several players disappeared' in m for _, m in self.sent))

    def test_alert_when_all_data_disappears(self):
        self._baseline({f'2999-02-{d:02d}': {'A': 'free', 'B': 'free'} for d in range(1, 5)})
        self.fb.tree['data'] = {}
        self.run_main()
        self.assertTrue(any('all calendar data disappeared' in m for _, m in self.sent))

    def test_single_player_clearing_their_own_days_is_not_an_alert(self):
        self._baseline({f'2999-02-{d:02d}': {'A': 'free'} for d in range(1, 10)})
        self.fb.tree['data'] = {}
        self.fb.tree['data']['2999-02-01'] = {'B': 'free'}
        self.run_main()
        self.assertEqual([m for _, m in self.sent if 'off with the calendar' in m], [])

    def test_alert_on_many_new_names_malformed_data_and_too_many_players(self):
        self._baseline({'2999-03-01': {'A': 'free'}})
        self.fb.tree['data'] = {'2999-03-01': {f'P{i}': 'free' for i in range(5)}}
        self.run_main()
        self.assertTrue(any('lots of new data at once' in m for _, m in self.sent))

        self.sent.clear()
        state = check.read_state(); state['last_anomaly_alert'] = 0; check.write_state(state)
        self.fb.tree['data'] = {'x': {'n': 'hacked'}, 'y': {'n': 'junk'}, 'z': 'str'}
        self.run_main()
        self.assertTrue(any('unexpected data' in m for _, m in self.sent))

    def test_alert_is_rate_limited_and_maintenance_mode_silences_it(self):
        self._baseline({f'2999-02-{d:02d}': {'A': 'free', 'B': 'free'} for d in range(1, 5)})
        self.fb.tree['data'] = {}
        self.run_main()
        alerts = lambda: [m for _, m in self.sent if 'off with the calendar' in m]
        self.assertEqual(len(alerts()), 1)
        # same problem again within the hour -> no second alert
        check.save_snapshot(check.flatten({f'2999-02-{d:02d}': {'A': 'free', 'B': 'free'} for d in range(1, 5)})[0])
        self.run_main()
        self.assertEqual(len(alerts()), 1)
        # maintenance mode: no alert even after the rate limit has passed
        open(check.MAINTENANCE_FILE, 'w').close()
        state = check.read_state(); state['last_anomaly_alert'] = 0; check.write_state(state)
        check.save_snapshot(check.flatten({f'2999-02-{d:02d}': {'A': 'free', 'B': 'free'} for d in range(1, 5)})[0])
        out = self.run_main()
        self.assertEqual(len(alerts()), 1)
        self.assertIn('maintenance mode is on', out)


class FailureAndBackupTests(CheckTestCase):
    def test_failure_alert_after_three_failed_runs_then_rate_limited(self):
        for i in range(1, 7):
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    raise ConnectionError('database down')
                except ConnectionError as e:
                    check.handle_failure(e)
            expected = 0 if i < check.FAILURES_BEFORE_ALERT else 1
            self.assertEqual(len(self.sent), expected, f'after failure #{i}')
        with contextlib.redirect_stdout(io.StringIO()):
            check.handle_success()
        self.assertEqual(check.read_state()['failures'], 0)

    def test_backups_are_pruned_per_kind(self):
        os.makedirs(check.BACKUP_DIR)
        for i in range(8):
            open(os.path.join(check.BACKUP_DIR, f'change-2026-01-0{i + 1}_000000.json.gz'), 'w').close()
        for i in range(5):
            open(os.path.join(check.BACKUP_DIR, f'weekly-2026-01-0{i + 1}_000000.json.gz'), 'w').close()
        self.fb.tree = {'data': {'2999-01-01': {'A': 'free'}}}
        with contextlib.redirect_stdout(io.StringIO()):
            check.take_backup('change')
            check.take_backup('weekly')
        files = os.listdir(check.BACKUP_DIR)
        self.assertEqual(sum(f.startswith('change-') for f in files), check.KEEP_BACKUPS['change'])
        self.assertEqual(sum(f.startswith('weekly-') for f in files), check.KEEP_BACKUPS['weekly'])


if __name__ == '__main__':
    unittest.main()
