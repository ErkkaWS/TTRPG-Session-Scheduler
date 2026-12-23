# TTRPG Session Scheduler

Fighting against the TTRPG curse: a publicly shared, login-free
availability calendar for TTRPG groups, including a Discord server
bot that "motivates" players to mark their availability in the
calendar and, of course, **ANNOUNCES** when a common session date is
found! 

Built with the assistance of Claude.

> **Note:** every Firebase and hosting URL in this repo is a
> placeholder. In the default setup there is no login, so the URL itself
> is the only thing keeping the calendar private — fill in your own
> values (see [Setup](#setup)) and don't post them publicly. If you want
> real access control, use the optional
> [Google sign-in version](#google-sign-in-version-optional).

<table>
<tr>
<td><img src="https://github.com/user-attachments/assets/55b680ff-213a-4972-8f7f-36f5a98225e0" width="500"></td>
<td><img src="https://github.com/user-attachments/assets/3777b15b-e1f2-419d-8228-5177202be737" width="500"></td>
</tr>
</table>

---

## Features

- **Login-free calendar** — type a nickname, click days to toggle *free* / *busy*, everyone sees it live
- **One month at a time** — current month + 3 more, rolls forward by itself; past days are locked; fits one screen on desktop and mobile
- **Smart Discord recaps** — who dropped by, plus a ranked list of candidate days
- **Session announcement** — one-time ping to a separate channel when enough people are free; reminders then pause until the session is over
- **Gentle reminders** — only after 3 quiet days
- **Confirmed session date** — the GM confirms a date; the bot announces it and reminds everyone 7 and 3 days before
- **Quiet mode** — once a date is found, edits that don't touch a candidate day no longer trigger recaps
- **Optional Google sign-in** — accounts, guests whose entries only the GM sees, and an admin panel
- **Self-monitoring** — alerts the GM if the bot breaks or the database looks tampered with
- **Backups and a plain-language log**
- **No dependencies** — the bot is Python 3 standard library only

## How it works

```
 Players ──► Static host (Netlify…)          Firebase Realtime DB ◄──┐
    └──────────── read / write ─────────────────►   ▲               │
                                                    │ read/write    │
                              cron, every 5 min ─► check.py ────────┘
                                                    │ webhook POST
                                                    ▼
                                         Discord  #schedule  #announce
```

The calendar is one static HTML file; all state lives in Firebase.
`check.py` is a separate process that doesn't care whether anyone has
the page open. Every 5 minutes it reads the database, logs who changed
what (and checks for tampering), then sends a recap or reminder if one
is due.

| Situation | What happens |
|---|---|
| Someone edits | Bot waits 15 min after the *last* edit (so one person can mark many days). **Leave** in the calendar skips the wait. |
| Recap, no candidate day | "*Ann, Bo and Cy made some updates, go check it out!*" — names **everyone** who edited since the last recap |
| Recap, candidate days exist | Same, plus a ranked list of days with ≥ `MIN_FREE_FOR_RECAP` free and nobody busy |
| A day reaches `ANNOUNCE_THRESHOLD` free (nobody busy) | `ANNOUNCEMENT_MESSAGE` to the **announce** channel (once per date) + the short recap to the schedule channel. Reminders stop. |
| 3 days with no edits **and** no schedule-channel message | Reminder |
| Session date has passed | Quiet for 3 more days, then reminders resume |
| GM confirms a session date (`meta/session_date`) | Announcement to the **announce** channel; general reminders pause; reminders to the schedule channel 7 and 3 days before, at `SESSION_REMINDER_HOUR` |
| Quiet mode (date found) | Recap only if the edit touched a day with ≥ `QUIET_FREE_THRESHOLD` free players, before or after the edit |

Every schedule-channel message restarts the 3-day reminder timer.

**Confirming the session date.** Set `meta/session_date` to `YYYY-MM-DD` —
in the Firebase console (Realtime Database → Data), or with the
**Confirm session date** button of the [login version](#google-sign-in-version-optional)'s
admin panel. Changing it announces the change; deleting it forgets the
date. A reminder whose time had already passed when the date was
confirmed is skipped, not sent late.

**Quiet mode.** Once a session date is found (a confirmed date, or an
*announced* day with at least `QUIET_FREE_THRESHOLD` free players) the
"X made some updates" recap would just be noise. It is then sent only if
the edit touched a day that has that many free players (before or after
the edit), e.g. someone drops out of the best day, or a second day
reaches the threshold. Skipped edits are logged as `Recap skipped`.
After a session, old entries for other future days stay in the calendar
— clear `data/` for a fresh start.

## Setup

**1. Firebase** — create a project, enable *Realtime Database*, paste
[`database.rules.json`](database.rules.json) into the **Rules** tab and
publish. Register a web app and copy its config into `calendar.html`
(`firebaseConfig`) and `check.py` (`FIREBASE_URL`).

**2. Hosting** — any static host; the page is self-contained. Put its
URL into `CALENDAR_LINK` in `check.py`. (The page has a `noindex` tag.)

**3. Discord** — create one webhook for each of two channels (updates,
and the "we found a date" announcement), then:
```bash
cp secrets.env.example secrets.env   # fill in the two webhook URLs
chmod 600 secrets.env
```

**4. Cron** on any always-on Linux box (e.g. a Raspberry Pi; Python 3 is all it needs):
```bash
chmod +x run.sh check.py
crontab -e
```
```
*/5 * * * * /path/to/run.sh >> /path/to/bot.log 2>&1
0 4 * * 0   /path/to/run.sh backup >> /path/to/bot.log 2>&1
```
The first run only records a baseline ("Change tracking started").
Optional: `logrotate.conf` keeps the log small.

## Google sign-in version (optional)

The default calendar has no accounts. If you want real access control,
use `calendar-login.html` with `database.rules.login.json` instead of
`calendar.html` with `database.rules.json`:

- Players sign in with Google and pick a nickname **that already exists
  in the calendar** (the GM's browser keeps the list of known names in
  sync with the entries). Nobody types a password into your page, and
  with an existing calendar nobody has to be added by hand.
- **Guests:** the GM invites a Google address in the admin panel. The
  guest chooses any new nickname; their entries are stored separately,
  are visible only to the GM (shown dashed) and never trigger recaps,
  reminders or announcements. Guests see the same calendar as players.
- **Admin panel:** confirm the session date, see who has signed in and
  which nicknames are still unclaimed, remove access or release a
  nickname, close registration, invite and remove guests.
- Registration is open until the GM closes it, so a Google account that
  guesses an unclaimed nickname could take it. Close registration (admin
  panel) once everyone has signed in; the GM can release a wrongly taken
  name.

**Setup** (about 15 minutes):

1. Firebase console → Authentication → Sign-in method: enable **Google**
   and **Email/Password** (the latter only for the bot). Authentication →
   Settings → Authorized domains: add your hosting domain.
2. Realtime Database → Rules: paste `database.rules.login.json` and
   publish. **Do this together with deploying the new page** — the old
   page stops working under these rules.
3. Fill in `firebaseConfig` in `calendar-login.html` (the same values
   as before; `authDomain` is required for sign-in) and deploy it as your
   calendar page.
4. Create the bot user: Authentication → Users → Add user (any e-mail,
   a long password). Copy its **UID**.
5. In the database (Data tab) add by hand: `bots/<bot UID>` = `true` and
   `admins/<your own UID>` = `true`. Your UID is shown on the "no access"
   screen if you sign in before this step. Nobody can grant admin rights
   from the page; it is only ever set here.
6. On the bot machine, add to `secrets.env`:
   `FIREBASE_BOT_EMAIL` and `FIREBASE_BOT_PASSWORD`, and set
   `FIREBASE_API_KEY` in `check.py` (Project settings → Web API key — not
   a secret). Run `./run.sh`; it should end quietly with `exit=0`.
7. Open the page and sign in as the GM. With an **existing calendar** the
   list of known names fills itself from the entries, so players can
   register right away. For a **new calendar with no entries yet** the
   list is empty: add each player's name once in the console as
   `known_names/<lowercase name>` = `Name`.
8. Send the link (Chrome or Safari — Google refuses sign-in inside
   Discord's built-in browser).

Rollback: paste your old rules back and re-deploy the old page; the bot
works with both.

Details: the bot is identified only by `bots/<uid>` (its e-mail is never
verified); every other rule requires a verified Google e-mail. The rules
are generated from `tools/login/build_rules.js` and tested with a
small bundled simulator (`node tools/login/test_rules.js
database.rules.login.json`, no dependencies) — rerun both if you edit
them, and do a final check in the console's **Rules playground**. Backups
(`backups/`) then contain players' e-mail addresses, so they are written
with mode 600.

## Settings

`calendar.html` (top of the `<script>`):
```javascript
const CAMPAIGN_NAME = "YOUR CAMPAIGN NAME HERE";
const INTRO_TITLE = "YOUR GAME TITLE";
const INTRO_SUBTITLE = "YOUR EDITION / YEAR";
const MONTHS_SHOWN = 4;     // current month + 3 more
const MIN_START = null;     // optional earliest month, e.g. [2027, 1] = Feb 2027
const COOLDOWN_MS_CLIENT = 15 * 60 * 1000; // must match COOLDOWN_MS in check.py
```

`check.py` (top of the file):
```python
FIREBASE_URL = 'https://YOUR_PROJECT_ID-default-rtdb.YOUR_REGION.firebasedatabase.app'
CALENDAR_LINK = 'https://YOUR_SITE.netlify.app/'
COOLDOWN_MS = 15 * 60 * 1000
REMINDER_INTERVAL_MS = 3 * 24 * 60 * 60 * 1000
POST_SESSION_QUIET_DAYS = 3
MIN_FREE_FOR_RECAP = 4
ANNOUNCE_THRESHOLD = 6
DATE_FORMAT = '%Y-%m-%d'
ANNOUNCEMENT_MESSAGE = 'Heads up — we found a shared session date! ...'
TIMEZONE = 'UTC'              # IANA name; used for the session reminder time
SESSION_REMINDER_DAYS = (7, 3)
SESSION_REMINDER_HOUR = 12    # local time (TIMEZONE)
QUIET_FREE_THRESHOLD = 6
FIREBASE_API_KEY = '...'      # login version only (not a secret)
```
Message texts, `KEEP_BACKUPS`, failure-alert settings and anomaly
thresholds are in the same block.

## Files

| File | |
|---|---|
| `calendar.html` | The whole calendar app (no login) |
| `calendar-login.html` | The same app with Google sign-in, guests and an admin panel (optional) |
| `check.py` | The bot (Python 3, stdlib only) |
| `run.sh` | Loads `secrets.env`, runs `check.py` (arguments are passed on) |
| `secrets.env.example` | Template for the two webhook URLs — never commit the filled-in copy |
| `database.rules.json` | Firebase rules for `calendar.html` |
| `database.rules.login.json` | Firebase rules for `calendar-login.html` (generated by `tools/login/build_rules.js`) |
| `tools/login/` | Rules generator, small rules simulator and its tests (Node, no dependencies) |
| `logrotate.conf` | Optional log rotation |
| `tests/` | Bot unit tests (Python) — run with the rules tests on every push by `.github/workflows/tests.yml` |

`.gitignore` excludes `secrets.env` and runtime files (`bot.log`,
`state.json`, `data_snapshot.json`, `backups/`, `maintenance`).

## Details

<details>
<summary><b>Database layout</b></summary>

```
data/<YYYY-MM-DD>/<nickname>   "free" | "busy"
meta/last_edit_time            ms timestamp of the latest edit
meta/last_editor               latest editor
meta/editors/<nickname>        true — everyone who edited since the last recap
meta/last_notified_edit_time   the edit the bot last reported on
meta/last_reminder_time        last message to the schedule channel
announced/<YYYY-MM-DD>         true — date already announced
title                          optional calendar title
meta/session_date              YYYY-MM-DD — the confirmed session date (set by the GM)
```

Login version only: `admins/<uid>`, `bots/<uid>` (set by hand in the
console), `players/<uid>` = `{name, email, guest?}`, `nicknames/<name>` =
`uid`, `known_names/<lowercase name>` = `Name`, `guest_invites/<e-mail,
dots as commas>` = `{guest: true, valid_until: <ms>}`,
`guest_marks/<uid>/<date>` = `free | busy`, `settings/closed` = `true`
(registration closed).

**Never delete `meta/` or `announced/` by hand.** An empty `meta/`
makes the bot think the group has been quiet forever, and it sends a
reminder right away. To clear the calendar, delete only `data/`.
</details>

<details>
<summary><b>Firebase rules</b></summary>

Reading and writing stay open (there are no accounts to check against),
but only well-formed data is accepted: `data/<date>/<name>` needs a
`YYYY-MM-DD` date, a name of at most 20 characters and the value `free`
or `busy`; `meta/*` and `announced/*` accept only the expected keys and
types; anything else is rejected.

Without logins the rules **cannot** stop someone with the URL from
deleting or overwriting entries — that's what the tamper alerts and
backups are for. (The [login version](#google-sign-in-version-optional)
does stop them.)
</details>

<details>
<summary><b>Alerts</b></summary>

All alerts go to the schedule channel, e.g. *Hey GM... something's off
with the calendar. Time to get to work!* (configurable).

- **Bot failures:** 3 failed runs in a row (database unreachable,
  Discord rejecting messages, a bug) → alert, then at most once per
  6 h. An undeliverable recap is not marked as sent and is retried.
- **Tampering:** each run is compared with the previous one. Alerts on
  all data disappearing or several players' entries vanishing, lots of
  new entries or names at once, malformed entries or unknown top-level
  branches, and more than `EXPECTED_MAX_PLAYERS` distinct names. At
  most one per hour.

**Maintenance mode:** before wiping or editing the database yourself,
`touch maintenance` next to `check.py`. Changes are still logged but
nothing alerts. Delete the file afterwards.
</details>

<details>
<summary><b>Backups and restore</b></summary>

`backups/change-….json.gz` after every processed batch of edits (keeps
5) and `backups/weekly-….json.gz` from `./run.sh backup` (keeps 3). A
few KB each; old ones are deleted automatically.

The rules forbid writing to the database root, so restore through the
Firebase console: Realtime Database → ⋮ → **Import JSON**, using an
unpacked backup (`gunzip -k backups/change-….json.gz`).
</details>

<details>
<summary><b>Log example</b></summary>

One plain line per event, appended to `bot.log` by cron:

```
2027-01-07 18:05  Anna marked free: 2027-01-14, 2027-01-15
2027-01-07 18:05  Ville changed free -> busy: 2027-01-14
2027-01-07 18:05  Next reminder in: 2 d 23 h
2027-01-07 18:10  Recap goes out 10 min from now (15 min after the last edit, by Anna)
2027-01-07 18:20  Processing edit batch: Anna, Ville (last edit 15 min ago)
2027-01-07 18:20  Message sent -> schedule: "Anna and Ville made some updates to the calendar!"
2027-01-07 18:20  Recap sent: 2 candidate days, best 2027-01-14 (5 free). Reminder timer reset
2027-01-10 18:25  ERROR: URLError: <urlopen error [Errno -3] Temporary failure in name resolution>
2027-01-10 18:30  ANOMALY: all calendar data disappeared
```
Errors are followed by an indented traceback; at most 10 change lines
are logged per run.
</details>

<details>
<summary><b>Testing</b></summary>

```bash
python3 -m unittest discover -s tests -v
```
Firebase and Discord are replaced with in-memory fakes, so the tests
run offline in milliseconds. They cover recap, reminder and
announcement rules, retry on failed sends, change logging, anomaly
detection, maintenance mode, failure alerts and backup pruning.
</details>

<details>
<summary><b>Implementation notes</b></summary>

- Firebase turns sequential numeric keys (names like `"1"`, `"2"`) into
  a JSON array instead of an object — the bot handles both shapes.
- Cloudflare (in front of Discord) rejects requests with no
  `User-Agent` header (HTTP 403, error 1010) — every request sets one.
- Nicknames are stripped of `. $ # [ ] /` in the browser (not allowed in
  Firebase keys).
- **Leave** backdates `meta/last_edit_time`, so the next bot run sends
  the recap immediately.
- The bot compares dates in UTC; days roll over at midnight UTC.
- **Why not GitHub Actions?** Scheduled workflows aren't guaranteed to
  run on time — runs were sometimes delayed by hours. Fine for a 3-day
  reminder, not for timely recaps, so the earlier Actions workflow and
  Node.js port were dropped in favor of `cron`.
</details>

## Security

- `secrets.env` (real webhook URLs) must never enter git history.
- In the default (login-free) version anyone with the calendar URL can edit it. For a friend group and a
  calendar holding only dates and nicknames that's a deliberate
  trade-off against logins; the validation rules, tamper alerts and
  backups limit the damage. If your data is more sensitive, add
  authentication.
