"""Scenario tests for the session date, its reminders and the quiet recap. No network.

Run from the repo root:   python3 -m unittest discover -s tests -v
"""
import contextlib, importlib.util, io, os, shutil, sys, tempfile, time, unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('check', os.path.join(ROOT, 'check.py'))
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
check.TIMEZONE = 'Europe/Helsinki'     # tests use a fixed zone so "noon local time" is deterministic
from zoneinfo import ZoneInfo
TZ = ZoneInfo(check.TIMEZONE)
H = 3600 * 1000
D = 24 * H


class Fake:
    def __init__(self, tree): self.tree = tree
    def get(self, path):
        node = self.tree
        if path == '':
            return node or None
        for p in path.split('/'):
            if isinstance(node, dict) and p in node: node = node[p]
            else: return None
        return node
    def put(self, path, value):
        parts = path.split('/')
        node = self.tree
        for p in parts[:-1]: node = node.setdefault(p, {})
        if value is None: node.pop(parts[-1], None)
        else: node[parts[-1]] = value


class SessionDateTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        check.STATE_PATH = os.path.join(self.tmp, 'tila.json')
        check.SNAPSHOT_PATH = os.path.join(self.tmp, 'snap.json')
        check.MAINTENANCE_FILE = os.path.join(self.tmp, 'huolto')
        check.BACKUP_DIR = os.path.join(self.tmp, 'vk')
        self.sent = []
        self.ok = True
        def fake_send(url, content, channel='schedule'):
            if not self.ok: return False
            self.sent.append((channel, content)); return True
        check.send_webhook = fake_send
        check.SCHEDULE_WEBHOOK = 'x'; check.ANNOUNCE_WEBHOOK = 'y'
        self.clock = datetime(2027, 2, 13, 12, 5, tzinfo=TZ)
        check.now_local = lambda: self.clock
        self.fb = None

    def tearDown(self): shutil.rmtree(self.tmp, ignore_errors=True)

    def sched(self): return [(k, m) for k, m in self.sent if k == 'schedule']
    def announce(self): return [m for k, m in self.sent if k == 'announce']

    def setup(self, session_date='2027-02-20', now_ms=None, **meta):
        self.now_ms = now_ms or int(self.clock.timestamp() * 1000)
        check.now_ms = lambda: self.now_ms
        meta.setdefault('last_reminder_time', self.now_ms - D)
        meta.setdefault('last_edit_time', self.now_ms - 2 * D)
        meta.setdefault('last_notified_edit_time', self.now_ms - 2 * D)
        if session_date is not None: meta['session_date'] = session_date
        data = {'2027-02-20': {n: 'free' for n in 'ABCDEF'}, '2027-02-21': {n: 'free' for n in 'ABCDE'}}
        self.fb = Fake({'data': data, 'meta': meta, 'announced': {'2027-02-20': True}})
        check.get_json, check.put_json = self.fb.get, self.fb.put

    def run_main(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            check.main()
        return buf.getvalue()

    def at(self, y, m, d, h=12, mi=5):
        self.clock = datetime(y, m, d, h, mi, tzinfo=TZ)
        self.now_ms = int(self.clock.timestamp() * 1000)
        check.now_ms = lambda: self.now_ms

    # ---- reading
    def test_date_formats(self):
        self.setup('20.2.2027');   self.assertEqual(str(check.read_session_date()[0]), '2027-02-20')
        self.setup('2027-02-21');  self.assertEqual(str(check.read_session_date()[0]), '2027-02-21')
        self.setup('"2027-02-20"'); self.assertEqual(str(check.read_session_date()[0]), '2027-02-20')
        self.setup('tomorrow')
        d, warn = check.read_session_date(); self.assertIsNone(d); self.assertIn('is not a valid date', warn)
        self.setup(None); self.assertEqual(check.read_session_date(), (None, None))

    # ---- 7-day reminder
    def test_seven_day_reminder_sent_once_at_noon(self):
        self.setup(); self.at(2027, 2, 13, 11, 59)          # 20.2. - 7 = 13.2.; 11:59 -> not yet
        self.run_main(); self.assertEqual(self.sched(), [])
        self.at(2027, 2, 13, 12, 0)
        self.run_main()
        self.assertEqual(len(self.sched()), 1)
        self.assertIn('The session is in a week: Sat 2027-02-20!', self.sched()[0][1])
        self.run_main(); self.run_main()
        self.assertEqual(len(self.sched()), 1)                  # not repeated

    def test_three_day_reminder_follows(self):
        self.setup(); self.at(2027, 2, 13, 12, 0); self.run_main()
        self.at(2027, 2, 16, 23, 0); self.run_main(); self.assertEqual(len(self.sched()), 1)
        self.at(2027, 2, 17, 12, 30); self.run_main()
        self.assertEqual(len(self.sched()), 2)
        self.assertIn('The session is in 3 days: Sat 2027-02-20!', self.sched()[1][1])
        self.at(2027, 2, 18, 12, 0); self.run_main(); self.assertEqual(len(self.sched()), 2)

    def test_reminder_resets_general_reminder_timer(self):
        self.setup(last_reminder_time=0); self.at(2027, 2, 13, 12, 0)
        self.fb.tree['meta']['last_reminder_time'] = 1
        self.run_main()
        self.assertGreater(self.fb.tree['meta']['last_reminder_time'], self.now_ms - 60000)

    # ---- confirmed late
    def test_late_confirmation_skips_stale_seven_day_reminder(self):
        self.setup(); self.at(2027, 2, 15, 9, 0)             # 5 days before: the 7-day reminder is 2 days old
        out = self.run_main()
        self.assertEqual(self.sched(), [])
        self.assertIn('skipped', out)
        self.at(2027, 2, 17, 12, 0); self.run_main()
        self.assertEqual(len(self.sched()), 1)
        self.assertIn('in 3 days', self.sched()[0][1])

    def test_confirmed_shortly_after_due_time_still_sends(self):
        self.setup(); self.at(2027, 2, 13, 20, 0)            # 8 h late -> still sent
        self.run_main(); self.assertEqual(len(self.sched()), 1)

    # ---- changing the date
    def test_changing_the_date_restarts_reminders(self):
        self.setup(); self.at(2027, 2, 13, 12, 0); self.run_main()
        self.assertEqual(len(self.sched()), 1)
        self.fb.tree['meta']['session_date'] = '2027-02-21'
        self.at(2027, 2, 14, 12, 0); self.run_main()          # 21.2. - 7 = 14.2.
        self.assertEqual(len(self.sched()), 2)
        self.assertIn('Sat', self.sched()[0][1]); self.assertIn('Sun 2027-02-21', self.sched()[1][1])

    # ---- general reminders
    def test_general_reminders_paused_while_date_is_ahead(self):
        self.setup(last_reminder_time=0, last_edit_time=1, last_notified_edit_time=1)
        self.fb.tree['data'] = {'2027-03-01': {'A': 'free'}}   # fewer than 6 free
        self.fb.tree['announced'] = {}
        self.at(2027, 2, 10, 15, 0)
        out = self.run_main()
        self.assertEqual(self.sched(), [])
        self.assertIn('General reminders paused: session date confirmed', out)

    def test_general_reminders_resume_three_days_after_session(self):
        self.setup(last_reminder_time=0, last_edit_time=1, last_notified_edit_time=1)
        self.fb.tree['data'] = {'2027-03-10': {'A': 'free'}}
        self.fb.tree['announced'] = {}
        self.at(2027, 2, 22, 15, 0); self.run_main()
        self.assertEqual(self.sent, [], 'quiet after the session')
        self.at(2027, 2, 24, 15, 0); self.run_main()
        self.assertEqual(len(self.sched()), 1)
        self.assertIn('Reminder: mark your availability', self.sched()[0][1])

    def test_no_session_date_behaves_as_before(self):
        self.setup(session_date=None, last_reminder_time=0, last_edit_time=1, last_notified_edit_time=1)
        self.fb.tree['data'] = {'2027-03-10': {'A': 'free'}}
        self.fb.tree['announced'] = {}
        self.run_main()
        self.assertEqual(len(self.sched()), 1)
        self.assertIn('Reminder: mark your availability', self.sched()[0][1])

    # ---- errors
    def test_failed_send_is_retried_and_not_marked(self):
        self.setup(); self.at(2027, 2, 13, 12, 0)
        self.ok = False
        with self.assertRaises(RuntimeError): self.run_main()
        self.assertEqual(check.read_state().get('session_reminders'), None)
        self.ok = True; self.run_main()
        self.assertEqual(len(self.sched()), 1)

    def test_status_line_shows_next_reminder(self):
        self.setup(); self.at(2027, 2, 1, 10, 0)
        out = self.run_main()
        self.assertIn('Session Sat 2027-02-20 (19 d left). Next reminder (7 d before): 2027-02-13 at 12:00', out)

    def test_after_session_no_session_reminders(self):
        self.setup(); self.at(2027, 2, 21, 12, 0)
        self.run_main()
        self.assertEqual([m for _, m in self.sched() if 'The session is' in m], [])

    # ---- confirmation announcement
    def test_confirmation_announced_once_to_announce_channel(self):
        self.setup(); self.at(2027, 2, 1, 10, 0)
        self.run_main()
        a = self.announce()
        self.assertEqual(len(a), 1)
        self.assertIn('SESSION DATE CONFIRMED: Sat 2027-02-20', a[0])
        self.assertIn(check.CALENDAR_LINK, a[0])
        self.run_main(); self.run_main()
        self.assertEqual(len(self.announce()), 1)
        self.assertEqual(self.sched(), [])          # not to the schedule channel

    def test_changed_date_announced_as_change(self):
        self.setup(); self.at(2027, 2, 1, 10, 0); self.run_main()
        self.fb.tree['meta']['session_date'] = '2027-02-21'
        self.run_main()
        a = self.announce()
        self.assertEqual(len(a), 2)
        self.assertIn('SESSION DATE CHANGED: Sun 2027-02-21', a[1])
        self.assertIn('was Sat 2027-02-20', a[1])

    def test_removing_and_readding_announces_again(self):
        self.setup(); self.at(2027, 2, 1, 10, 0); self.run_main()
        del self.fb.tree['meta']['session_date']
        out = self.run_main()
        self.assertIn('confirmation removed', out)
        self.fb.tree['meta']['session_date'] = '2027-02-20'
        self.run_main()
        self.assertEqual(len(self.announce()), 2)
        self.assertIn('CONFIRMED', self.announce()[1])

    def test_next_session_after_old_one_is_plain_confirmation(self):
        self.setup(); self.at(2027, 2, 1, 10, 0); self.run_main()
        self.at(2027, 3, 1, 10, 0)                       # the old date has passed
        self.fb.tree['meta']['session_date'] = '2027-03-13'
        self.run_main()
        self.assertIn('SESSION DATE CONFIRMED: Sat 2027-03-13', self.announce()[-1])

    def test_failed_announcement_is_retried(self):
        self.setup(); self.at(2027, 2, 1, 10, 0)
        self.ok = False
        with self.assertRaises(RuntimeError): self.run_main()
        self.assertIsNone(check.read_state().get('confirmed_session'))
        self.ok = True; self.run_main()
        self.assertEqual(len(self.announce()), 1)

    def test_past_date_not_announced(self):
        self.setup(); self.at(2027, 2, 25, 10, 0)
        self.run_main()
        self.assertEqual(self.announce(), [])

    def test_invalid_value_does_not_clear_state(self):
        self.setup(); self.at(2027, 2, 1, 10, 0); self.run_main()
        self.fb.tree['meta']['session_date'] = 'tomorrow'
        out = self.run_main()
        self.assertIn('WARNING', out)
        self.fb.tree['meta']['session_date'] = '2027-02-20'
        self.run_main()
        self.assertEqual(len(self.announce()), 1)         # no new announcement


# ----------------------------------------------------------------------------
# Quiet recap: once a session date is found, only edits touching a 6-free day get a recap
# ----------------------------------------------------------------------------

class QuietRecapTests(SessionDateTestCase):
    def base(self, data=None, session_date=None, minutes_since_edit=None):
        self.at(2027, 2, 10, 12, 5)
        self.setup(session_date=session_date)
        self.fb.tree['data'] = data if data is not None else {
            '2027-02-20': {n: 'free' for n in 'ABCDEF'},
            '2027-02-21': {n: 'free' for n in 'ABCDE'},
            '2027-02-22': {'A': 'free'},
        }
        m = self.fb.tree['meta']
        m['last_edit_time'] = m['last_notified_edit_time'] = self.now_ms - 3 * D
        m['last_reminder_time'] = self.now_ms - D           # no general reminder
        self.fb.tree['announced'] = {'2027-02-20': True}
        self.run_main()                                      # baseline snapshot
        self.sent.clear()

    def edit(self, date, name, value, minutes_ago=20, editor='B'):
        d = self.fb.tree['data'].setdefault(date, {})
        if value is None: d.pop(name, None)
        else: d[name] = value
        m = self.fb.tree['meta']
        m['last_edit_time'] = self.now_ms - minutes_ago * 60000
        m['last_editor'] = editor; m.setdefault('editors', {})[editor] = True

    def sched_n(self): return len(self.sched())

    def test_quiet_when_edit_on_non_hot_day(self):
        self.base()
        self.edit('2027-02-22', 'B', 'free')
        out = self.run_main()
        self.assertEqual(self.sent, [])
        self.assertIn('Recap skipped', out)
        self.assertEqual(self.fb.tree['meta']['last_notified_edit_time'], self.fb.tree['meta']['last_edit_time'])

    def test_recap_when_edit_hits_day_with_six(self):
        self.base()
        self.edit('2027-02-20', 'F', 'busy')                  # 6 -> 5 free
        self.run_main()
        self.assertEqual(self.sched_n(), 1)

    def test_recap_when_a_day_reaches_six(self):
        self.base()
        self.edit('2027-02-21', 'F', 'free')                    # 5 -> 6 free
        self.run_main()
        self.assertEqual(self.sched_n(), 1)

    def test_recap_when_entry_removed_from_six_day(self):
        self.base()
        self.edit('2027-02-20', 'F', None)
        self.run_main()
        self.assertEqual(self.sched_n(), 1)

    def test_normal_recap_when_no_game_day_found(self):
        d = {'2027-02-20': {n: 'free' for n in 'ABCD'}, '2027-02-21': {n: 'free' for n in 'ABC'}}
        self.base(data=d)
        self.edit('2027-02-22', 'B', 'free')
        self.run_main()
        self.assertEqual(self.sched_n(), 1)

    def test_quiet_when_session_date_confirmed_even_without_six(self):
        d = {'2027-02-20': {n: 'free' for n in 'ABC'}, '2027-02-21': {n: 'free' for n in 'AB'}}
        self.base(data=d, session_date='2027-02-20')
        self.edit('2027-02-21', 'C', 'free')
        out = self.run_main()
        self.assertEqual(self.sent, [])
        self.assertIn('Recap skipped', out)

    def test_flag_cleared_after_recap(self):
        self.base()
        self.edit('2027-02-21', 'F', 'free'); self.run_main()        # a second day reaches 6 free
        self.assertEqual(self.sched_n(), 1)
        self.assertNotIn('hot_change', check.read_state())
        self.at(2027, 2, 10, 13, 5)
        self.edit('2027-02-22', 'C', 'free'); self.run_main()
        self.assertEqual(self.sched_n(), 1)                      # no new message

    def test_hot_edit_remembered_across_runs_within_cooldown(self):
        self.base()
        self.edit('2027-02-20', 'F', 'busy', minutes_ago=5)   # hot, cooldown not over
        self.run_main(); self.assertEqual(self.sent, [])
        self.assertTrue(check.read_state().get('hot_change'))
        self.at(2027, 2, 10, 12, 10)
        self.edit('2027-02-22', 'C', 'free', minutes_ago=5)     # not hot, a new edit restarts the cooldown
        self.run_main(); self.assertEqual(self.sent, [])
        self.at(2027, 2, 10, 12, 30)                              # cooldown over
        self.fb.tree['meta']['last_edit_time'] = self.now_ms - 20 * 60000
        self.run_main()
        self.assertEqual(self.sched_n(), 1)                      # the hot change was remembered

    def test_first_run_without_snapshot_does_not_flag(self):
        self.at(2027, 2, 10, 12, 5); self.setup()
        self.assertNotIn('hot_change', check.read_state())

    def test_unannounced_six_free_day_is_not_silenced(self):
        """A 6-free day that was never announced (e.g. the very first run) must still get its announcement."""
        self.base()
        del self.fb.tree['announced']
        self.edit('2027-02-22', 'B', 'free')           # an edit elsewhere
        self.run_main()
        self.assertEqual([c for c, _ in self.sent], ['announce', 'schedule'])
        self.assertTrue(self.fb.tree['announced']['2027-02-20'])
        self.sent.clear()
        self.at(2027, 2, 10, 13, 5)
        self.edit('2027-02-22', 'C', 'free')           # now it is announced -> quiet
        self.run_main()
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
