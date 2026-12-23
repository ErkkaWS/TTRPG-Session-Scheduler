#!/usr/bin/env python3
# ============================================================
# SESSION SCHEDULER — CHECK SCRIPT
#
# Runs every few minutes from cron on any always-on Linux box
# (e.g. a Raspberry Pi). Python 3 standard library only — nothing
# to install. It:
#   * reads the calendar from Firebase and posts recaps / reminders /
#     "we found a date!" announcements to Discord webhooks
#   * logs who changed what, in plain language
#   * alerts the GM if it breaks or if the data looks tampered with
#   * keeps a few local backups of the database
#
#   python3 check.py           normal check (what cron runs)
#   python3 check.py backup    take the weekly backup and exit
# ============================================================

import gzip
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:          # Python < 3.9
    ZoneInfo = None

__version__ = '2.1.0'

# ============================================================
# CUSTOMIZE THESE VALUES
# ============================================================

# Your Firebase Realtime Database URL (same project as calendar.html)
FIREBASE_URL = 'https://YOUR_PROJECT_ID-default-rtdb.YOUR_REGION.firebasedatabase.app'

# The public URL where the calendar is hosted (e.g. your Netlify site)
CALENDAR_LINK = 'https://YOUR_SITE.netlify.app/'

# How long to wait after the last edit before sending a recap
COOLDOWN_MS = 15 * 60 * 1000   # keep in sync with COOLDOWN_MS_CLIENT in calendar.html

# Reminder rule: nudge the group only if NOTHING has been posted to the
# schedule channel AND the calendar hasn't been edited for this long.
REMINDER_INTERVAL_MS = 3 * 24 * 60 * 60 * 1000

# Quiet period after a found session date has passed, before reminders resume
POST_SESSION_QUIET_DAYS = 3

# Minimum number of people free on a day for it to count as a candidate
MIN_FREE_FOR_RECAP = 4

# Free count that triggers the "we found a date!" announcement
# (announce channel, once per date). A day only counts if nobody is busy.
ANNOUNCE_THRESHOLD = 6

# How dates are written in Discord messages and in the log (strftime format)
DATE_FORMAT = '%Y-%m-%d'

# Confirmed session date (the GM sets meta/session_date from the calendar's
# admin panel, or by hand in the Firebase console as YYYY-MM-DD).
# Reminders go to the schedule channel this many days before the session,
# at SESSION_REMINDER_HOUR local time (TIMEZONE below).
SESSION_REMINDER_DAYS = (7, 3)
SESSION_REMINDER_HOUR = 12
SESSION_REMINDER_MAX_LATE_H = 24      # a reminder older than this is skipped (e.g. date confirmed late)
TIMEZONE = 'UTC'                      # IANA name, e.g. 'Europe/Helsinki' or 'America/New_York'
SESSION_CONFIRMED_MESSAGE = '**SESSION DATE CONFIRMED: {date}**\n\nMark it in your calendars!'
SESSION_CHANGED_MESSAGE = '**SESSION DATE CHANGED: {date}** (was {old})\n\nMark the new date in your calendars!'

# Quiet mode: once a session date has been found (a day with at least this many
# free players, or a confirmed session date), the "X made some updates" recap is
# only sent when the edit touched a day that has this many free players
# (before or after the edit). Everything else stays quiet.
QUIET_FREE_THRESHOLD = 6

# Messages (Discord markdown is fine)
ANNOUNCEMENT_MESSAGE = 'Heads up — we found a shared session date! Time to get the party together.'
REMINDER_MESSAGE = 'Reminder: mark your availability in the calendar so we can find a shared session date!'
ALERT_MESSAGE = "Hey GM... something's off with the calendar. Time to get to work!"
ALERT_MESSAGE_WITH_REASON = "Hey GM... something's off with the calendar: {reason}. Time to get to work!"

# Backups: how many of each kind to keep (oldest are deleted automatically).
# 'change' = taken after every processed batch of edits, 'weekly' = `check.py backup`
KEEP_BACKUPS = {'weekly': 3, 'change': 5}

# Failure alert: tell the schedule channel after this many failed runs in a row
# (3 runs x 5 min = 15 min), then at most once per ALERT_INTERVAL_MS.
FAILURES_BEFORE_ALERT = 3
ALERT_INTERVAL_MS = 6 * 60 * 60 * 1000

# Tampering / anomaly alerts. Each run compares the database with the previous run (~5 min).
MAX_NAME_LENGTH = 20            # must match calendar.html and database.rules.json
REMOVED_ENTRIES = 6             # this many entries vanish ...
REMOVED_NAMES = 2               # ... from at least this many different names
ADDED_ENTRIES = 40              # this many new entries at once
ADDED_NAMES = 4                 # or this many new names at once
WEIRD_ENTRIES = 3               # malformed entries / unknown top-level branches
EXPECTED_MAX_PLAYERS = 12       # more different names than this in total
ANOMALY_ALERT_INTERVAL_MS = 60 * 60 * 1000

# ============================================================

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(SCRIPT_DIR, 'state.json')                # failure counter, last alert times
SNAPSHOT_PATH = os.path.join(SCRIPT_DIR, 'data_snapshot.json')     # data as of the previous run
BACKUP_DIR = os.path.join(SCRIPT_DIR, 'backups')
MAINTENANCE_FILE = os.path.join(SCRIPT_DIR, 'maintenance')         # if this file exists, anomaly alerts are paused

# Bot login. Only needed with the login version of the calendar (calendar-login.html
# + database.rules.login.json): create an Email/Password user for the bot in
# Firebase Authentication and add its UID under bots/ in the database.
# Without these the bot works as before (open rules).
# The Web API key is not a secret (it is also in the calendar page).
FIREBASE_API_KEY = os.environ.get('FIREBASE_API_KEY') or 'YOUR_FIREBASE_WEB_API_KEY'
IDENTITY_URL = 'https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword'
FIREBASE_BOT_EMAIL = os.environ.get('FIREBASE_BOT_EMAIL')
FIREBASE_BOT_PASSWORD = os.environ.get('FIREBASE_BOT_PASSWORD')

SCHEDULE_WEBHOOK = os.environ.get('DISCORD_WEBHOOK_SCHEDULE')
ANNOUNCE_WEBHOOK = os.environ.get('DISCORD_WEBHOOK_ANNOUNCE')

DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
ALLOWED_VALUES = ('free', 'busy')
KNOWN_BRANCHES = ('data', 'meta', 'announced', 'title',
                  # login version: access control and guest data
                  'guest_invites', 'players', 'nicknames', 'admins', 'bots', 'known_names', 'guest_marks', 'settings')
HEADERS_JSON = {'Content-Type': 'application/json',
                # Cloudflare (in front of Discord) rejects requests without a User-Agent
                'User-Agent': 'SessionScheduler/2.0 (cron script)'}


# ------------------------------------------------------------
# Small helpers
# ------------------------------------------------------------

def log(message):
    print(f"{datetime.now().strftime('%Y-%m-%d %H:%M')}  {message}", flush=True)


def duration(ms):
    """Human-readable duration: '2 d 5 h', '5 h 12 min', '12 min'."""
    minutes = max(0, int(ms // 60000))
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return f'{days} d {hours} h'
    if hours:
        return f'{hours} h {mins} min'
    return f'{mins} min'


def format_date(key):
    try:
        return datetime.strptime(key, '%Y-%m-%d').strftime(DATE_FORMAT)
    except ValueError:
        return key


def now_local():
    """Current time in TIMEZONE (a function of its own so tests can replace it)."""
    if ZoneInfo is not None:
        try:
            return datetime.now(ZoneInfo(TIMEZONE))
        except Exception:
            pass
    return datetime.now(timezone.utc)


def local_tz():
    return now_local().tzinfo


def today_key():
    return now_local().astimezone(timezone.utc).strftime('%Y-%m-%d')


WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


def short_date(d):
    """date -> 'Sat 2027-02-20' (follows DATE_FORMAT)"""
    return f'{WEEKDAYS[d.weekday()]} {d.strftime(DATE_FORMAT)}'


def now_ms():
    return int(time.time() * 1000)


# ------------------------------------------------------------
# Firebase and Discord I/O
# ------------------------------------------------------------

_ID_TOKEN = None


def bot_login():
    """Signs in with the bot's Email/Password user; returns an ID token (None if no credentials are set)."""
    global _ID_TOKEN
    if not (FIREBASE_BOT_EMAIL and FIREBASE_BOT_PASSWORD):
        return None
    if _ID_TOKEN:
        return _ID_TOKEN
    url = f'{IDENTITY_URL}?key={FIREBASE_API_KEY}'
    body = json.dumps({'email': FIREBASE_BOT_EMAIL, 'password': FIREBASE_BOT_PASSWORD,
                       'returnSecureToken': True}).encode('utf-8')
    req = urllib.request.Request(url, data=body, method='POST', headers=HEADERS_JSON)
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            _ID_TOKEN = json.loads(res.read().decode('utf-8'))['idToken']
    except urllib.error.HTTPError as e:
        try:
            reason = json.loads(e.read().decode('utf-8'))['error']['message']
        except Exception:
            reason = f'HTTP {e.code}'
        raise RuntimeError(f'Bot login to Firebase failed: {reason}') from None
    return _ID_TOKEN


def _fb_url(path):
    url = f'{FIREBASE_URL}/{path}.json'
    token = bot_login()
    return f'{url}?auth={token}' if token else url


def _fb_open(req, path):
    try:
        return urllib.request.urlopen(req, timeout=15)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError(f'Firebase rejected the request ({e.code}) at "{path}": '
                               'check the rules and the bot login') from None
        raise


def get_json(path):
    req = urllib.request.Request(_fb_url(path), headers={'User-Agent': HEADERS_JSON['User-Agent']})
    with _fb_open(req, path) as res:
        raw = res.read().decode('utf-8')
        return json.loads(raw) if raw != 'null' else None


def put_json(path, value):
    data = json.dumps(value).encode('utf-8')
    req = urllib.request.Request(_fb_url(path), data=data, method='PUT', headers=HEADERS_JSON)
    with _fb_open(req, path):
        pass


def send_webhook(url, content, channel='schedule'):
    """Posts to a Discord webhook. Returns True on success; logs and returns False otherwise."""
    title = content.split('\n')[0].strip('*')[:90]
    if not url:
        log(f'ERROR: webhook URL for "{channel}" is missing (environment variable empty or misnamed). '
            f'Message not sent: "{title}"')
        return False
    data = json.dumps({'content': content}).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST', headers=HEADERS_JSON)
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            if res.status < 200 or res.status >= 300:
                log(f'ERROR: Discord rejected the message ({channel}), status {res.status}: "{title}"')
                return False
            log(f'Message sent -> {channel}: "{title}"')
            return True
    except urllib.error.HTTPError as e:
        log(f'ERROR: Discord rejected the message ({channel}), status {e.code}: '
            f'{e.read().decode("utf-8", "ignore")[:200]} | message: "{title}"')
        return False


def send_or_raise(url, content, channel='schedule'):
    """Like send_webhook, but raises on failure so the batch is NOT marked as done and gets retried."""
    if not send_webhook(url, content, channel):
        raise RuntimeError(f'Sending to the "{channel}" channel failed')


# ------------------------------------------------------------
# Data helpers
# ------------------------------------------------------------

def analyse_days(data):
    """Counts free/busy per upcoming day."""
    today = today_key()
    days = []
    for key, entries in (data or {}).items():
        if key < today:
            continue
        if isinstance(entries, dict):
            values = list(entries.values())
        elif isinstance(entries, list):
            # Firebase turns sequential numeric keys ("1","2","3") into a JSON array
            values = [v for v in entries if v is not None]
        else:
            values = []
        days.append({'key': key, 'free': values.count('free'), 'busy': values.count('busy')})
    return days


def best_days(days, min_free):
    candidates = [d for d in days if d['free'] >= min_free and d['busy'] == 0]
    candidates.sort(key=lambda d: d['free'], reverse=True)
    return candidates


def format_day_list(days):
    return '\n'.join(f"{format_date(d['key'])} — {d['free']} players" for d in days)


def join_names(names):
    names = [n for n in names if n]
    if not names:
        return 'Someone'
    if len(names) == 1:
        return names[0]
    return ', '.join(names[:-1]) + ' and ' + names[-1]


def get_editors(last_editor):
    """Everyone who edited since the last recap (falls back to the last editor)."""
    raw = get_json('meta/editors') or {}
    if isinstance(raw, dict):
        names = list(raw.keys())
    elif isinstance(raw, list):
        names = [str(i) for i, v in enumerate(raw) if v]
    else:
        names = []
    names = sorted(names, key=str.lower)
    if not names and last_editor:
        names = [last_editor]
    return names


# ------------------------------------------------------------
# State kept locally (failure counter, alert timestamps)
# ------------------------------------------------------------

def read_state():
    try:
        with open(STATE_PATH, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def write_state(state):
    try:
        with open(STATE_PATH, 'w', encoding='utf-8') as f:
            json.dump(state, f)
    except Exception as e:
        log(f'WARNING: could not save state: {e}')


# ------------------------------------------------------------
# Change tracking: who did what + tamper alerts
# ------------------------------------------------------------

def flatten(data):
    """Returns ({(date, name): value}, [malformed (date, name) entries])."""
    flat, weird = {}, []
    if not isinstance(data, dict):
        return flat, ([('data', type(data).__name__)] if data else [])
    for date, entries in data.items():
        if isinstance(entries, dict):
            pairs = entries.items()
        elif isinstance(entries, list):
            pairs = [(str(i), v) for i, v in enumerate(entries) if v is not None]
        else:
            weird.append((date, '-'))
            continue
        for name, value in pairs:
            flat[(date, name)] = value
            if not (DATE_RE.match(date) and 1 <= len(name) <= MAX_NAME_LENGTH and value in ALLOWED_VALUES):
                weird.append((date, name))
    return flat, weird


def load_snapshot():
    try:
        with open(SNAPSHOT_PATH, encoding='utf-8') as f:
            return {(d, n): v for d, n, v in json.load(f)}
    except Exception:
        return None


def save_snapshot(flat):
    try:
        with open(SNAPSHOT_PATH, 'w', encoding='utf-8') as f:
            json.dump([[d, n, v] for (d, n), v in flat.items()], f, ensure_ascii=False)
    except Exception as e:
        log(f'WARNING: could not save change-tracking snapshot: {e}')


def _dates_text(dates, limit=8):
    dates = sorted(dates)
    text = ', '.join(format_date(d) if DATE_RE.match(d) else d for d in dates[:limit])
    return text + (f' (+{len(dates) - limit} more)' if len(dates) > limit else '')


def _candidate_days(flat):
    """Days with at least QUIET_FREE_THRESHOLD free players and nobody busy."""
    counts = {}
    for (date, _), value in flat.items():
        c = counts.setdefault(date, [0, 0])
        if value == 'free':
            c[0] += 1
        elif value == 'busy':
            c[1] += 1
    return {d for d, (free, busy) in counts.items() if free >= QUIET_FREE_THRESHOLD and busy == 0}


def change_touched_candidate_day(previous, current):
    changed = {k[0] for k in set(previous) | set(current) if previous.get(k) != current.get(k)}
    return bool(changed & (_candidate_days(previous) | _candidate_days(current)))


def log_changes(previous, current):
    """Writes 'who did what' lines by comparing with the previous run."""
    events = {}   # (name, action) -> [dates]
    for key, value in current.items():
        date, name = key
        if key not in previous:
            action = {'free': 'marked free', 'busy': 'marked busy'}.get(value, f'added value "{value}"')
            events.setdefault((name, action), []).append(date)
        elif previous[key] != value:
            events.setdefault((name, f'changed {previous[key]} -> {value}'), []).append(date)
    for key in previous:
        if key not in current:
            events.setdefault((key[1], 'removed their entry'), []).append(key[0])
    lines = [f'{name} {action}: {_dates_text(dates)}' for (name, action), dates in sorted(events.items())]
    for line in lines[:10]:
        log(line)
    if len(lines) > 10:
        log(f'... and {len(lines) - 10} more changes ({sum(len(v) for v in events.values())} entries in total)')


def find_anomalies(previous, current, weird, unknown_branches):
    reasons = []
    added = [k for k in current if k not in previous]
    removed = [k for k in previous if k not in current]
    removed_names = {n for _, n in removed}
    new_names = {n for _, n in current} - {n for _, n in previous}
    all_names = {n for _, n in current}

    if len(weird) + len(unknown_branches) >= WEIRD_ENTRIES:
        text = f'unexpected data in the database ({len(weird)} malformed entries'
        if unknown_branches:
            text += f', unknown branches: {", ".join(unknown_branches)}'
        reasons.append(text + ')')
    if len(previous) >= 5 and not current:
        reasons.append('all calendar data disappeared')
    elif len(removed) >= REMOVED_ENTRIES and len(removed_names) >= REMOVED_NAMES:
        reasons.append(f'entries of several players disappeared ({len(removed)} entries, {len(removed_names)} names)')
    if len(added) >= ADDED_ENTRIES or len(new_names) >= ADDED_NAMES:
        reasons.append(f'lots of new data at once ({len(added)} entries, {len(new_names)} new names)')
    if len(all_names) > EXPECTED_MAX_PLAYERS:
        reasons.append(f'{len(all_names)} different names in the calendar (expected at most {EXPECTED_MAX_PLAYERS})')
    return reasons


def track_changes(root):
    current, weird = flatten(root.get('data') or {})
    unknown = [k for k in root.keys() if k not in KNOWN_BRANCHES]
    previous = load_snapshot()

    if previous is None:
        log(f'Change tracking started ({len(current)} entries in the database)')
        save_snapshot(current)
        return

    log_changes(previous, current)
    if change_touched_candidate_day(previous, current):
        state0 = read_state()
        state0['hot_change'] = True      # cleared when the recap has been handled
        write_state(state0)

    reasons = find_anomalies(previous, current, weird, unknown)
    if reasons:
        text = '; '.join(reasons)
        if os.path.exists(MAINTENANCE_FILE):
            log(f'Anomaly noticed but maintenance mode is on, no alert: {text}')
        else:
            state = read_state()
            now = now_ms()
            if now - state.get('last_anomaly_alert', 0) >= ANOMALY_ALERT_INTERVAL_MS:
                log(f'ANOMALY: {text}')
                if send_webhook(SCHEDULE_WEBHOOK,
                                f'*{ALERT_MESSAGE_WITH_REASON.format(reason=reasons[0])}*\n\n{CALENDAR_LINK}',
                                'schedule (ALERT)'):
                    state['last_anomaly_alert'] = now
                    write_state(state)
            else:
                log(f'ANOMALY (alert already sent within the last hour): {text}')
    save_snapshot(current)


# ------------------------------------------------------------
# Backups
# ------------------------------------------------------------

def take_backup(kind):
    """Saves the whole database as a gzipped JSON file and prunes old backups of that kind."""
    try:
        data = get_json('')
        os.makedirs(BACKUP_DIR, exist_ok=True)
        name = f"{kind}-{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.json.gz"
        path = os.path.join(BACKUP_DIR, name)
        with gzip.open(path, 'wt', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.chmod(path, 0o600)     # may contain players' e-mail addresses (login version)
        files = sorted(x for x in os.listdir(BACKUP_DIR) if x.startswith(kind + '-'))
        stale = files[:-KEEP_BACKUPS[kind]]
        for old in stale:
            os.remove(os.path.join(BACKUP_DIR, old))
        log(f'Backup saved ({kind}): {name}, {os.path.getsize(path)} bytes | '
            f'{len(files) - len(stale)}/{KEEP_BACKUPS[kind]} {kind} backups kept')
    except Exception as e:
        log(f'WARNING: backup failed ({kind}): {type(e).__name__}: {e}')


# ------------------------------------------------------------
# Reminder and recap
# ------------------------------------------------------------

def reset_reminder_timer():
    # Every message to the schedule channel restarts the reminder countdown
    put_json('meta/last_reminder_time', now_ms())


def mark_done(last_edit_time, names):
    put_json('meta/last_notified_edit_time', last_edit_time)
    for n in names:
        put_json(f'meta/editors/{n}', None)
    state = read_state()
    if state.pop('hot_change', None) is not None:
        write_state(state)
    take_backup('change')


def read_session_date():
    """Reads the session date the GM confirmed (meta/session_date). Returns (date | None, warning | None).
    Accepts 2027-02-20 and 20.2.2027."""
    raw = get_json('meta/session_date')
    if raw is None or str(raw).strip() == '':
        return None, None
    text = str(raw).strip().strip('"')
    for fmt in ('%Y-%m-%d', '%d.%m.%Y'):
        try:
            return datetime.strptime(text, fmt).date(), None
        except ValueError:
            pass
    return None, f'meta/session_date is not a valid date: "{raw}" (use the format 2027-02-20)'


def session_reminder_text(session_date, days):
    if days == 7:
        when = 'in a week'
    elif days == 1:
        when = 'tomorrow'
    else:
        when = f'in {days} days'
    return f'*The session is {when}: {short_date(session_date)}!*\n\n{CALENDAR_LINK}'


def run_session_date(session_date):
    """Announces a confirmed/changed session date and sends the reminders. Returns a status line for the log."""
    now = now_local()
    today = now.date()
    if session_date < today:
        return None   # session is over; run_reminder handles the quiet period

    key = session_date.isoformat()

    # Announce that the date was confirmed (once per date; a change is announced separately)
    state = read_state()
    if state.get('confirmed_session') != key:
        old = state.get('confirmed_session')
        old_date = None
        if old:
            try:
                old_date = datetime.strptime(old, '%Y-%m-%d').date()
            except ValueError:
                pass
        if old_date and old_date >= today:
            message = SESSION_CHANGED_MESSAGE.format(date=short_date(session_date), old=short_date(old_date))
        else:
            message = SESSION_CONFIRMED_MESSAGE.format(date=short_date(session_date))
        send_or_raise(ANNOUNCE_WEBHOOK, f'{message}\n\n{CALENDAR_LINK}', 'announce')
        state['confirmed_session'] = key
        write_state(state)
        log(f'Session date confirmation announced: {short_date(session_date)}')

    def due_time(n):
        d = session_date - timedelta(days=n)
        return datetime(d.year, d.month, d.day, SESSION_REMINDER_HOUR, 0, tzinfo=local_tz())

    state = read_state()
    sent = list(state.get('session_reminders', {}).get(key, []))
    due = [n for n in sorted(SESSION_REMINDER_DAYS) if now >= due_time(n) and n not in sent]

    fresh = [n for n in due if now - due_time(n) <= timedelta(hours=SESSION_REMINDER_MAX_LATE_H)]
    result = None
    if fresh:
        n = min(fresh)   # if several are due at once, only the most recent one is sent
        left = (session_date - today).days
        send_or_raise(SCHEDULE_WEBHOOK, session_reminder_text(session_date, left))
        reset_reminder_timer()
        result = (f'Session reminder sent ({n} d before, session {short_date(session_date)}). '
                  'General reminder timer reset')
    elif due:
        result = (f'Session reminder ({", ".join(str(n) for n in due)} d) skipped: '
                  'its time had passed before the date was confirmed')
    if due:
        sent = sorted(set(sent) | set(due))
        state['session_reminders'] = {key: sent}   # old sessions are forgotten at the same time
        write_state(state)
        if result:
            log(result)

    upcoming = [n for n in sorted(SESSION_REMINDER_DAYS, reverse=True) if n not in sent]
    left = (session_date - today).days
    text = f'Session {short_date(session_date)} ({left} d left).'
    if upcoming:
        e = due_time(upcoming[0])
        return f'{text} Next reminder ({upcoming[0]} d before): {e.strftime(DATE_FORMAT)} at {SESSION_REMINDER_HOUR}:00'
    return f'{text} All session reminders sent'


def forget_session_date():
    """If the GM clears meta/session_date, forget the announced date (a new confirmation is announced again)."""
    state = read_state()
    if state.pop('confirmed_session', None) is not None:
        write_state(state)
        log('Session date confirmation removed (meta/session_date is empty)')


def run_reminder(days, session_date=None):
    """Returns the status line for the log (e.g. time left until the next reminder)."""
    today_local = now_local().date()
    if session_date and session_date >= today_local:
        return f'General reminders paused: session date confirmed ({short_date(session_date)})'

    valid = [d for d in days if d['busy'] == 0]
    best = max(valid, key=lambda d: d['free'], default=None)
    if best and best['free'] >= ANNOUNCE_THRESHOLD:
        return f"Reminders paused: session date found ({format_date(best['key'])}, {best['free']} free)"

    today = today_key()
    announced = get_json('announced') or {}
    past_sessions = sorted(k for k in announced.keys() if k < today)
    if session_date and session_date < today_local:
        # a confirmed session date that has passed: same quiet period as for announced dates
        past_sessions = sorted(set(past_sessions) | {session_date.isoformat()})
    if past_sessions:
        last = past_sessions[-1]
        last_dt = datetime.strptime(last, '%Y-%m-%d').replace(tzinfo=timezone.utc)
        days_since = (now_local().astimezone(timezone.utc) - last_dt) / timedelta(days=1)
        if days_since < POST_SESSION_QUIET_DAYS:
            left = (POST_SESSION_QUIET_DAYS - days_since) * 24 * 3600 * 1000
            return f'Reminders paused after the {format_date(last)} session, resuming in {duration(left)}'

    last_reminder = get_json('meta/last_reminder_time')
    last_edit = get_json('meta/last_edit_time')
    now = now_ms()
    waits = []
    if last_reminder:
        waits.append(last_reminder + REMINDER_INTERVAL_MS - now)
    if last_edit:
        waits.append(last_edit + REMINDER_INTERVAL_MS - now)
    remaining = max(waits, default=0)
    if remaining > 0:
        return f'Next reminder in: {duration(remaining)}'

    send_or_raise(SCHEDULE_WEBHOOK, f'*{REMINDER_MESSAGE}*\n\n{CALENDAR_LINK}')
    put_json('meta/last_reminder_time', now)
    return f'Reminder sent. Next reminder in: {duration(REMINDER_INTERVAL_MS)}'


def run_recap(days, data, session_date=None):
    """Returns a status line for the log, or None if there is nothing to say."""
    last_edit_time = get_json('meta/last_edit_time')
    last_editor = get_json('meta/last_editor')
    last_notified = get_json('meta/last_notified_edit_time')

    if not last_edit_time or last_notified == last_edit_time:
        return None

    elapsed = now_ms() - last_edit_time
    if elapsed < COOLDOWN_MS:
        return (f'Recap goes out {duration(COOLDOWN_MS - elapsed)} from now '
                f'({duration(COOLDOWN_MS)} after the last edit, by {last_editor})')

    names = get_editors(last_editor)
    who = join_names(names)
    log(f'Processing edit batch: {", ".join(names) or "-"} (last edit {duration(elapsed)} ago)')

    if not data:
        mark_done(last_edit_time, names)
        return 'Calendar is empty, no recap sent'

    candidates = best_days(days, MIN_FREE_FOR_RECAP)

    announced_days = get_json('announced') or {}
    found = bool(session_date) or any(d['free'] >= QUIET_FREE_THRESHOLD and announced_days.get(d['key'])
                                      for d in candidates)
    if found and not read_state().get('hot_change'):
        mark_done(last_edit_time, names)
        return (f'Recap skipped: a session date has been found and the edit did not touch a day '
                f'with {QUIET_FREE_THRESHOLD} free players')

    if not candidates:
        send_or_raise(SCHEDULE_WEBHOOK, f'*{who} made some updates, go check it out!*\n\n{CALENDAR_LINK}')
        reset_reminder_timer()
        mark_done(last_edit_time, names)
        return f'Light recap sent (no candidate days yet, threshold is {MIN_FREE_FOR_RECAP} free). Reminder timer reset'

    top = candidates[0]['free']
    if top < ANNOUNCE_THRESHOLD:
        send_or_raise(SCHEDULE_WEBHOOK,
                      f'*{who} made some updates to the calendar!\n\n'
                      f'Possible session days: {len(candidates)}\n\n'
                      f'{format_day_list(candidates[:10])}*\n\n{CALENDAR_LINK}')
        reset_reminder_timer()
        result = (f'Recap sent: {len(candidates)} candidate days, best {format_date(candidates[0]["key"])} '
                  f'({top} free). Reminder timer reset')
    else:
        # Announcement first: if the schedule message fails and the batch is retried,
        # the announcement won't repeat (the date is already recorded as announced).
        announced = get_json('announced') or {}
        new_day = next((d for d in candidates if d['free'] == top and not announced.get(d['key'])), None)
        if new_day:
            send_or_raise(ANNOUNCE_WEBHOOK, f'{ANNOUNCEMENT_MESSAGE}\n\n{CALENDAR_LINK}', 'announce')
            put_json(f"announced/{new_day['key']}", True)
            log(f"Session date {format_date(new_day['key'])} recorded as announced ({top} free)")
        send_or_raise(SCHEDULE_WEBHOOK, f'*{who} made some updates to the calendar!*\n\n{CALENDAR_LINK}')
        reset_reminder_timer()
        result = ('Short message sent' + (' + session announcement' if new_day else ' (date already announced earlier)')
                  + f', {top} free. Reminder timer reset')

    mark_done(last_edit_time, names)
    return result


# ------------------------------------------------------------
# Error handling and entry point
# ------------------------------------------------------------

def handle_success():
    state = read_state()
    if state.get('failures'):
        log(f"Recovered: the previous {state['failures']} runs failed, working again")
        state['failures'] = 0
        write_state(state)


def handle_failure(error):
    log(f'ERROR: {type(error).__name__}: {error}')
    for line in traceback.format_exc().rstrip().splitlines():
        print(f'    {line}', flush=True)
    state = read_state()
    state['failures'] = state.get('failures', 0) + 1
    now = now_ms()
    log(f"Failed runs in a row: {state['failures']} (alert after {FAILURES_BEFORE_ALERT})")
    if state['failures'] >= FAILURES_BEFORE_ALERT and now - state.get('last_alert', 0) >= ALERT_INTERVAL_MS:
        try:
            if send_webhook(SCHEDULE_WEBHOOK, f'*{ALERT_MESSAGE}*\n\n{CALENDAR_LINK}', 'schedule (ALERT)'):
                state['last_alert'] = now
        except Exception as e:
            log(f'WARNING: could not send the failure alert: {e}')
    write_state(state)


def main():
    root = get_json('') or {}
    data = root.get('data') or {}
    days = analyse_days(data)

    track_changes(root)
    session_date, warning = read_session_date()
    if warning:
        log(f'WARNING: {warning}')
    recap = run_recap(days, data, session_date)
    if recap:
        log(recap)
    if session_date:
        line = run_session_date(session_date)
        if line:
            log(line)
    elif not warning:
        forget_session_date()
    log(run_reminder(days, session_date))


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'backup':
        log(f'Weekly backup (check.py {__version__})')
        take_backup('weekly')
        sys.exit(0)
    try:
        main()
        handle_success()
    except Exception as e:
        handle_failure(e)
        sys.exit(1)
