# 100% vibe coded with Claude sonnet5: TTRPG Session Scheduler

Fighting against the TTRPG curse: a publicly shared, login-free
availability calendar for TTRPG groups, including a Discord server
bot that "motivates" players to mark their availability in the
calendar and, of course, **ANNOUNCES** when a common session date is
found!

> **Note:** every Firebase and hosting URL in this repo is a
> placeholder. The app is designed so that no login is required to
> use it, which means the URL itself is the only thing keeping it
> private — see [Configuration](#configuration) to fill in your own
> values.

<table>
<tr>
<td><img src="https://github.com/user-attachments/assets/55b680ff-213a-4972-8f7f-36f5a98225e0" width="500"></td>
<td><img src="https://github.com/user-attachments/assets/3777b15b-e1f2-419d-8228-5177202be737" width="500"></td>
</tr>
</table>

---

## Features

- **Login-free calendar.** Players type a nickname and click days to
  toggle *free* / *busy*. Everyone sees everyone's marks live.
- **One month at a time.** Arrow buttons, arrow keys or a dropdown to
  move around. Always shows the current month plus the next 3 and
  updates itself as time passes. Past days can't be edited. The whole
  calendar fits on one screen, on desktop and on mobile.
- **Smart Discord recaps.** After edits settle, the bot posts who
  dropped by, plus a ranked list of candidate days.
- **Session announcements.** When enough people are free on a day
  (and nobody is busy), a one-time announcement goes to a separate
  channel and the reminders stop until the session has been played.
- **Gentle reminders.** Only after 3 quiet days — no spam while people
  are active.
- **Plain-language log.** One line per event: who changed what, when
  the next reminder is due, what the bot sent.
- **Self-monitoring.** Alerts the GM in Discord if the bot breaks or
  if the database starts to look tampered with.
- **Automatic backups** of the database, with automatic cleanup.
- **Zero dependencies.** The bot is Python 3 standard library only.

## Built from

- **Frontend:** a single static HTML file (`calendar.html`) — no
  framework, no build step. Vanilla JS + CSS, Firebase JS SDK loaded
  via `<script>` tag. All the campaign-specific text (name, intro
  title, month window) lives in one clearly marked config block near
  the top of the `<script>` section.
- **Database:** Firebase Realtime Database (free tier). No accounts;
  access is restricted by [validation rules](#firebase-rules) instead.
- **Hosting:** any static host works (Netlify, Vercel, GitHub Pages,
  your own server).
- **Bot:** `check.py`, a single Python 3 script (stdlib only).
- **Scheduling:** `cron` on an always-on Linux box, e.g. a Raspberry
  Pi. See [Why not GitHub Actions](#why-not-github-actions).
- **Notifications:** plain Discord incoming webhooks — no bot
  application, no gateway connection, just HTTP POST.

## How it works

```
┌─────────────┐        ┌──────────────────┐        ┌─────────────┐
│  Player's   │  HTTPS │  Static hosting  │        │  Firebase   │
│  browser    │◄──────►│  (e.g. Netlify)  │        │  Realtime   │
│             │        │                  │        │  Database   │
└──────┬──────┘        └──────────────────┘        └──────▲──────┘
       │                                                   │
       └───────────────── read / write ────────────────────┤
                                                           │
                                                   ┌───────┴───────┐
                                                   │   check.py    │
                                                   │ (cron, every  │
                                                   │   5 minutes)  │
                                                   └───────┬───────┘
                                                           │
                                                   webhook (POST)
                                                           │
                                                   ┌───────▼───────┐
                                                   │    Discord    │
                                                   │   #schedule   │
                                                   │   #announce   │
                                                   └───────────────┘
```

The calendar page is fully static (no server of its own) — all state
lives in Firebase. The check script is a separate, independent
process; it doesn't matter whether anyone has the calendar open when
it runs. Every 5 minutes it:

1. Pulls the whole database from Firebase
2. Compares it with the previous run, logs who did what, and checks
   for suspicious changes
3. Sends a recap if edits have settled (see below)
4. Sends a reminder if the calendar has been quiet for 3 days
5. Writes back a little state (last notified edit, announced dates)
   so it never repeats itself

### Database layout

```
data/<YYYY-MM-DD>/<nickname>   "free" | "busy"
meta/last_edit_time            ms timestamp of the latest edit
meta/last_editor               nickname of the latest editor
meta/editors/<nickname>        true — everyone who edited since the last recap
meta/last_notified_edit_time   the edit the bot last reported on
meta/last_reminder_time        last message sent to the schedule channel
announced/<YYYY-MM-DD>         true — session date already announced
title                          optional calendar title
```

> **Never delete `meta/` or `announced/` by hand** to "clean up". An
> empty `meta/` makes the bot think the group has been quiet forever
> and it sends a reminder right away. To clear the calendar, delete
> only `data/`.

### Reminder and recap rules

| Situation | What happens |
|---|---|
| Someone edits the calendar | Bot waits `COOLDOWN_MS` (15 min) after the *last* edit, so one person can mark many days first. Pressing **Leave** in the calendar skips the wait. |
| Recap, no candidate days | Short message: "*Ann, Bo and Cy made some updates, go check it out!*" |
| Recap, candidate days exist | "*… made some updates to the calendar!*" plus a ranked list of days with at least `MIN_FREE_FOR_RECAP` free players and nobody busy |
| A day reaches `ANNOUNCE_THRESHOLD` free players (nobody busy) | One-time `ANNOUNCEMENT_MESSAGE` to the **announce** channel, plus only the short "*… made some updates*" message to the schedule channel. Reminders stop. |
| 3 days with no edits **and** no message to the schedule channel | Reminder to the schedule channel |
| Session date has passed | Reminders stay quiet for `POST_SESSION_QUIET_DAYS` (3), then resume |

Every message sent to the schedule channel (recap or reminder)
restarts the 3-day reminder countdown, so the group is never pinged
more often than it needs to be. The recap names **everyone** who edited
since the previous recap, not just the last person.

An announced date is only announced once, even if people keep editing
the calendar afterwards. After a session has been played, old entries
for other future days stay in the calendar — clear `data/` if you want
a fresh start.

## Customizing it for your group

**`calendar.html`**, near the top of the `<script>` tag:
```javascript
const CAMPAIGN_NAME = "YOUR CAMPAIGN NAME HERE";
const INTRO_TITLE = "YOUR GAME TITLE";
const INTRO_SUBTITLE = "YOUR EDITION / YEAR";
const MONTHS_SHOWN = 4;     // current month + 3 more, rolls forward automatically
const MIN_START = null;     // optional: never show months before this, e.g. [2027, 1] = Feb 2027
const COOLDOWN_MS_CLIENT = 15 * 60 * 1000; // must match COOLDOWN_MS in check.py
```

**`check.py`**, near the top of the file:
```python
FIREBASE_URL = 'https://YOUR_PROJECT_ID-default-rtdb.YOUR_REGION.firebasedatabase.app'
CALENDAR_LINK = 'https://YOUR_SITE.netlify.app/'
COOLDOWN_MS = 15 * 60 * 1000
REMINDER_INTERVAL_MS = 3 * 24 * 60 * 60 * 1000
POST_SESSION_QUIET_DAYS = 3
MIN_FREE_FOR_RECAP = 4
ANNOUNCE_THRESHOLD = 6
DATE_FORMAT = '%Y-%m-%d'          # how dates look in Discord and in the log
ANNOUNCEMENT_MESSAGE = 'Heads up — we found a shared session date! ...'
```

The message texts, backup retention (`KEEP_BACKUPS`), failure-alert
settings and anomaly thresholds are in the same block.

## Files

| File | What it is |
|---|---|
| `calendar.html` | The whole calendar app, single file |
| `check.py` | The bot (Python 3, standard library only) |
| `run.sh` | Startup wrapper — loads secrets, then runs `check.py` (arguments are passed on) |
| `secrets.env.example` | Template for the two webhook URLs — copy to `secrets.env`, never commit the filled-in version |
| `database.rules.json` | Firebase security rules to paste into the console |
| `logrotate.conf` | Optional logrotate config to keep the log file small |
| `tests/test_check.py` | Unit tests for the bot (no network needed) |
| `.github/workflows/tests.yml` | Runs the tests on every push |

`.gitignore` excludes `secrets.env` and the files the bot creates at
runtime (`bot.log`, `state.json`, `data_snapshot.json`, `backups/`,
`maintenance`).

## Configuration

### 1. Firebase

1. Create a project at [console.firebase.google.com](https://console.firebase.google.com)
2. Enable **Realtime Database**
3. Open the **Rules** tab, paste the contents of
   [`database.rules.json`](database.rules.json) and **Publish**
   (see [Firebase rules](#firebase-rules) for what they do).
   Firebase's default "test mode" rules expire after 30 days — the
   rules from this repo don't.
4. Register a web app, copy the `firebaseConfig` values
5. Paste them into the `firebaseConfig` block at the top of
   `calendar.html`, and set the matching `FIREBASE_URL` in `check.py`

### 2. Hosting the calendar

Any static host works — `calendar.html` is fully self-contained, no
build step. Put the resulting URL into `CALENDAR_LINK` in `check.py`.
The page contains a `noindex` tag so search engines skip it.

### 3. Discord webhooks

1. Channel settings → Integrations → Webhooks → New Webhook, for each
   of two channels (regular updates, and the big "we found a date"
   announcement)
2. `cp secrets.env.example secrets.env`
3. Fill in the real webhook URLs in `secrets.env`
4. `chmod 600 secrets.env`

### 4. Scheduling the bot

Recommended: `cron` on any always-on Linux machine (e.g. a Raspberry
Pi). Python 3 is all it needs.

```bash
chmod +x run.sh check.py
crontab -e
```
Add:
```
*/5 * * * * /path/to/run.sh >> /path/to/bot.log 2>&1
0 4 * * 0   /path/to/run.sh backup >> /path/to/bot.log 2>&1
```
The first line is the check, the second a weekly backup (Sunday 04:00).

On the first run the bot only records a baseline ("Change tracking
started") — nothing is reported until the second run.

Optional: `sudo cp logrotate.conf /etc/logrotate.d/session-scheduler`
(edit the path inside first).

### Why not GitHub Actions

An earlier version of this repo ran the check as a scheduled GitHub
Action. GitHub does not guarantee sub-5-minute scheduling, and in
practice scheduled runs were sometimes delayed by hours under load
(GitHub's own docs: "the schedule event can be delayed … some queued
jobs may be dropped"). That is fine for a 3-day reminder and not
reliable for timely recaps, so the workflow and the Node.js port were
removed. A dedicated machine with `cron` was far more consistent.

## Firebase rules

[`database.rules.json`](database.rules.json) keeps the database open
for reading and writing (there are no accounts to check against) but
only accepts well-formed data:

- `data/<date>/<name>`: date must look like `YYYY-MM-DD`, name at most
  20 characters, value exactly `free` or `busy`
- `meta/*` and `announced/*`: only the expected keys and value types
- anything else is rejected, so nobody can park arbitrary data in your
  database

What the rules **cannot** do without logins: stop someone who has the
URL from deleting or overwriting entries. That's why the bot watches
for tampering ([below](#alerts)) and keeps backups.

## Alerts

All alerts go to the **schedule channel** as a short message to the GM,
for example: *Hey GM... something's off with the calendar. Time to get
to work!* (the text is configurable).

- **Bot failures.** If 3 runs in a row fail (database unreachable,
  Discord rejecting messages, a bug), the bot sends an alert, then at
  most one every 6 hours. A recap that couldn't be delivered is *not*
  marked as sent — it is retried on the next run.
- **Tampering / anomalies.** Each run compares the database with the
  previous run (~5 minutes earlier) and alerts on:
  - all data disappearing, or entries of several players vanishing at once
  - lots of new entries or many new names at once
  - malformed entries or unknown top-level branches
  - more distinct names than `EXPECTED_MAX_PLAYERS`

  At most one anomaly alert per hour. The thresholds are constants at
  the top of `check.py`.

**Maintenance mode:** if you are about to wipe or edit the database
yourself, create an empty file named `maintenance` next to `check.py`
(`touch maintenance`) so the bot logs the changes but doesn't alert.
Delete the file afterwards.

## Backups

- `change-…json.gz` — taken after every processed batch of edits
  (keeps the latest 5)
- `weekly-…json.gz` — `./run.sh backup`, from cron (keeps the latest 3)

They live in `backups/` next to the script and are a few KB each, so
the SD card is never at risk. Old ones are deleted automatically.
The numbers are `KEEP_BACKUPS` in `check.py`.

**Restoring:** the security rules (deliberately) forbid writing to the
database root, so restore through the Firebase console: Realtime
Database → ⋮ menu → **Import JSON**, with an unpacked backup
(`gunzip -k backups/change-….json.gz`). Backups are plain JSON.

## Log

The bot writes one plain line per event to stdout (cron appends it to
`bot.log`):

```
2027-01-07 18:05  Anna marked free: 2027-01-14, 2027-01-15
2027-01-07 18:05  Ville changed free -> busy: 2027-01-14
2027-01-07 18:05  Next reminder in: 2 d 23 h
2027-01-07 18:10  Recap goes out 10 min from now (15 min after the last edit, by Anna)
2027-01-07 18:20  Processing edit batch: Anna, Ville (last edit 15 min ago)
2027-01-07 18:20  Message sent -> schedule: "Anna and Ville made some updates to the calendar!"
2027-01-07 18:20  Recap sent: 2 candidate days, best 2027-01-14 (5 free). Reminder timer reset
2027-01-10 18:25  Message sent -> schedule: "Reminder: mark your availability in the calendar ..."
2027-01-10 18:25  ERROR: URLError: <urlopen error [Errno -3] Temporary failure in name resolution>
2027-01-10 18:30  ANOMALY: all calendar data disappeared
```

Errors are followed by an indented traceback. At most 10 change lines
are logged per run, then "… and N more changes".

## Testing

```bash
python3 -m unittest discover -s tests -v
```

The tests replace Firebase and Discord with in-memory fakes, so they
run offline in milliseconds. They cover recap/reminder/announcement
rules, retry on failed sends, change logging, anomaly detection and
rate limiting, maintenance mode, failure alerts and backup pruning.
GitHub Actions runs them on every push.

## Implementation notes

- **Firebase silently converts sequential numeric keys into a JSON
  array** instead of an object (e.g. if player names happen to be
  `"1"`, `"2"`, `"3"`) — the bot handles both shapes.
- **Cloudflare (in front of Discord) rejects HTTP requests with no
  `User-Agent` header** (HTTP 403, Cloudflare error 1010) — every
  request sets an explicit one.
- **Nicknames** are stripped of `. $ # [ ] /` in the browser, because
  Firebase doesn't allow those characters in keys.
- **The "Leave" button** backdates `meta/last_edit_time`, so the next
  bot run sends the recap immediately instead of waiting out the
  cooldown.
- **Dates are compared in UTC** by the bot; days roll over at midnight
  UTC.

## Security note

- `secrets.env` (real webhook URLs) must never enter git history —
  only the `.example` template belongs in this repo.
- Anyone who has the calendar URL can edit it. For a group of friends
  and a calendar that holds only dates and nicknames, that is a
  deliberate trade-off against making everyone log in; the validation
  rules, tamper alerts and backups are there to limit the damage. If
  your data is more sensitive than that, add authentication instead.
- Treat the Firebase `databaseURL` and your calendar URL as semi-secret
  and don't post them publicly.
