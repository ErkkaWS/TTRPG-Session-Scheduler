# TTRPG Session Scheduler

Fighting against the TTRPG curse: a shared availability calendar for
TTRPG groups with Google sign-in, including a Discord server bot that
"motivates" players to mark their availability in the calendar and, of
course, **ANNOUNCES** when a common session date is found!

Built with the assistance of Claude.

> **Note:** every Firebase and hosting URL in this repo is a
> placeholder. Fill in your own values (see *Setup* below) and keep
> `secrets.env` out of git.

## Features

- **Google sign-in** — players sign in with Google and pick the nickname they already use; nobody types a password into your page and the GM never adds players by hand
- **Calendar** — click days to toggle *free* / *busy*, everyone sees it live; current month + 3 more, rolls forward by itself; past days are locked; fits one screen on desktop and mobile
- **Guests** — the GM invites a Google address; the guest's entries are visible only to the GM and never trigger a message
- **Admin panel** — confirm the session date, see who has signed in, remove access, close registration, invite guests
- **Smart Discord recaps** — who dropped by, plus a ranked list of candidate days
- **Session announcement** — one-time ping to a separate channel when enough people are free; reminders then pause until the session is over
- **Confirmed session date** — the bot announces it and reminds everyone 7 and 3 days before
- **Quiet mode** — once a date is found, edits that don't touch a candidate day no longer trigger recaps
- **Gentle reminders** — only after 3 quiet days
- **Self-monitoring** — alerts the GM if the bot breaks or the database looks tampered with
- **Backups, a plain-language log, no dependencies** — the bot is Python 3 standard library only
  
<table>
<tr>
<td><img src="https://github.com/user-attachments/assets/5c2e781a-3236-4330-89c4-5918c8c3b96e" width="500"></td>
<td><img src="https://github.com/user-attachments/assets/4e4cf37c-dea6-4c2c-9b6b-8643123fbf04" width="500"></td>
</tr>
<tr>
<td colspan="2" align="center"><img src="https://github.com/user-attachments/assets/2742bc32-0aa1-4580-afe0-383b55e5c431" width="500" alt="Admin panel"></td>
</tr>
</table>




<details>
<summary><b>How it works</b></summary>

```
 Players ──► Static host (Netlify…) ──► Firebase Auth (Google)
    └──────────── read / write ─────────────►  Firebase Realtime DB ◄──┐
                                                    ▲                  │
                                                    │ read/write       │
                              cron, every 5 min ─► check.py ───────────┘
                                                    │ webhook POST
                                                    ▼
                                         Discord  #schedule  #announce
```

The calendar is one static HTML file; all state lives in Firebase.
`check.py` is a separate process that doesn't care whether anyone has
the page open; it signs in to Firebase with its own bot account. Every
5 minutes it reads the database, logs who changed what (and checks for
tampering), then sends a recap or reminder if one is due.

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
| A guest edits | Nothing — guest entries are invisible to players and to the bot's counting |

Every schedule-channel message restarts the 3-day reminder timer.
After a session, old entries for other future days stay in the calendar
— clear `data/` for a fresh start.

**Confirming the session date.** Use the **Confirm session date**
button in the admin panel (or set `meta/session_date` to `YYYY-MM-DD`
in the Firebase console). Changing it announces the change; deleting it
forgets the date. A reminder whose time had already passed when the
date was confirmed is skipped, not sent late.

**Quiet mode.** Once a session date is found (a confirmed date, or an
*announced* day with at least `QUIET_FREE_THRESHOLD` free players) the
"X made some updates" recap would just be noise. It is then sent only if
the edit touched a day that has that many free players (before or after
the edit), e.g. someone drops out of the best day, or a second day
reaches the threshold. Skipped edits are logged as `Recap skipped`.
</details>

<details>
<summary><b>Players, guests and the GM</b></summary>

- **Players** sign in with Google and enter the nickname they use in
  the calendar. It has to be one that already exists (the GM's browser
  keeps a list of known names in sync with the entries), and each name
  can be claimed by one Google account. Registration stays open until
  the GM closes it in the admin panel, so a Google account that guesses
  an unclaimed nickname could take it — close registration once
  everyone has signed in; the GM can release a wrongly taken name.
- **Guests** are invited by the GM (Google address + number of days).
  The guest picks any new nickname. Guests see the same calendar as
  players, but their own entries are stored separately and are visible
  only to the GM (shown dashed). They never trigger recaps, reminders or
  announcements.
- **The GM** (admin) can also play: sign in, enter your nickname like
  everyone else, or choose "continue without a nickname".
- Players should open the link in Chrome or Safari — Google refuses
  sign-in inside Discord's built-in browser (the page shows a hint when
  it detects one).
</details>

<details>
<summary><b>Setup</b> (about 15–20 minutes)</summary>

**1. Firebase** — create a project and
- enable *Realtime Database*, paste
  [`database.rules.login.json`](database.rules.login.json) into the
  **Rules** tab (publish it);
- Authentication → Sign-in method: enable **Google** and
  **Email/Password** (the latter is only for the bot);
- Authentication → Settings → Authorized domains: add your hosting
  domain;
- register a web app and copy its config into `calendar-login.html`
  (`firebaseConfig`) and `check.py` (`FIREBASE_URL`, `FIREBASE_API_KEY`
  — the Web API key is not a secret).

**2. Hosting** — any static host; the page is self-contained. Put its
URL into `CALENDAR_LINK` in `check.py`. (The page has a `noindex` tag.)

**3. Bot account and admin** — Authentication → Users → *Add user*
for the bot (any e-mail, a long password) and copy its **UID**. In the
database (Data tab) add by hand `bots/<bot UID>` = `true`. Then open
the calendar and sign in with your own Google account once (this creates
your user); copy your **UID** from Authentication → Users and add
`admins/<your UID>` = `true` in the Data tab. Reload the page, and the
Admin button appears. Nobody can grant admin rights from the page; it is
only ever set here.

**4. Discord** — create one webhook for each of two channels (updates,
and the "we found a date" announcement), then:
```bash
cp secrets.env.example secrets.env   # fill in the webhooks and the bot login
chmod 600 secrets.env
```

**5. Cron** on any always-on Linux box (e.g. a Raspberry Pi; Python 3 is all it needs):
```bash
chmod +x run.sh check.py
crontab -e
```
```
*/5 * * * * /path/to/run.sh >> /path/to/bot.log 2>&1
0 4 * * 0   /path/to/run.sh backup >> /path/to/bot.log 2>&1
```
The first run only records a baseline ("Change tracking started").
Run `./run.sh` once by hand first; it should end quietly with `exit=0`.
Optional: `logrotate.conf` keeps the log small.

**6. First players** — with an **existing calendar** the list of known
names fills itself when the GM opens the page, so players can register
right away. For a **new calendar with no entries yet** the list is
empty: add each player's name once in the console as
`known_names/<lowercase name>` = `Name`. Then send the link.

**Switching from the legacy version:** publish the new rules and deploy
`calendar-login.html` at the same time (the old page stops working under
the login rules). Existing entries carry over, and rolling back is just
pasting the old rules and page back; the bot works with both.
</details>

<details>
<summary><b>Settings</b></summary>

`calendar-login.html` (top of the `<script>`):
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
FIREBASE_API_KEY = 'YOUR_FIREBASE_WEB_API_KEY'   # not a secret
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
```
Message texts, `KEEP_BACKUPS`, failure-alert settings and anomaly
thresholds are in the same block. The bot's Firebase login comes from
`FIREBASE_BOT_EMAIL` and `FIREBASE_BOT_PASSWORD` in `secrets.env`.
</details>

<details>
<summary><b>Files</b></summary>

| File | |
|---|---|
| `calendar-login.html` | The whole calendar app: Google sign-in, guests, admin panel |
| `database.rules.login.json` | Firebase rules for it (generated by `tools/login/build_rules.js`) |
| `check.py` | The bot (Python 3, stdlib only) |
| `run.sh` | Loads `secrets.env`, runs `check.py` (arguments are passed on) |
| `secrets.env.example` | Template for the webhook URLs and the bot login — never commit the filled-in copy |
| `tools/login/` | Rules generator, small rules simulator and its tests (Node, no dependencies) |
| `logrotate.conf` | Optional log rotation |
| `tests/` | Bot unit tests (Python); run together with the rules tests on every push by `.github/workflows/tests.yml` |
| `calendar.html`, `database.rules.json` | Legacy login-free version (see below) |

`.gitignore` excludes `secrets.env` and runtime files (`bot.log`,
`state.json`, `data_snapshot.json`, `backups/`, `maintenance`).
</details>

<details>
<summary><b>Legacy: login-free version (not recommended)</b></summary>

`calendar.html` with `database.rules.json` is the original version
without accounts: players type a nickname and anyone who has the URL can
edit — and wipe — the calendar. The rules can only check that data is
well-formed, so the tamper alerts and backups are the only protection.
It is kept for existing installations and quick experiments; it has no
guests, admin panel or session-date button (set `meta/session_date` in
the console instead). The bot works with it unchanged — just leave
`FIREBASE_BOT_EMAIL` unset. New setups should use the sign-in version.
</details>

<details>
<summary><b>Database layout</b></summary>

```
data/<YYYY-MM-DD>/<nickname>   "free" | "busy"
meta/last_edit_time            ms timestamp of the latest edit
meta/last_editor               latest editor
meta/editors/<nickname>        true — everyone who edited since the last recap
meta/last_notified_edit_time   the edit the bot last reported on
meta/last_reminder_time        last message to the schedule channel
meta/session_date              YYYY-MM-DD — the confirmed session date (admin)
announced/<YYYY-MM-DD>         true — date already announced
title                          optional calendar title

admins/<uid>                   true — set by hand in the console
bots/<uid>                     true — the bot's account, set by hand
players/<uid>                  {name, email, guest?}
nicknames/<name>               uid that claimed the nickname
known_names/<lowercase name>   canonical spelling, synced by the admin's browser
guest_invites/<e-mail>         {guest: true, valid_until: <ms>} — dots in the address stored as commas
guest_marks/<uid>/<date>       "free" | "busy" — a guest's own entries (readable by that guest and the admin only)
settings/closed                true — registration closed
```

**Never delete `meta/` or `announced/` by hand.** An empty `meta/`
makes the bot think the group has been quiet forever, and it sends a
reminder right away. To clear the calendar, delete only `data/`.
</details>

<details>
<summary><b>Firebase rules</b></summary>

Every rule requires a signed-in Google account with a **verified
e-mail**; the bot is recognised only by `bots/<uid>` (its e-mail is
never verified).

- **Reading** the calendar needs a registered player or an active guest.
  Nobody else can read anything except a single nickname lookup
  (`known_names/<name>`, `nicknames/<name>`) and their own rows. Guest
  entries are readable only by that guest and the admin.
- **Writing:** a player can write only under their own nickname, plus
  the `meta` fields the bot needs for recaps; a guest can write only
  their own `guest_marks`, never `meta` (so guests cannot trigger a
  recap); only the admin sets the session date, invites guests, closes
  registration or removes access; only the bot writes its own
  bookkeeping.
- **Registering:** a nickname claim must be a known name (players) or
  a new name (guests with an active invitation); it is write-once, and
  only the admin can release it.

The rules are generated from `tools/login/build_rules.js`, so the tested
rule is the published rule. Rerun the generator and the tests if you
edit them, and do a final check in the console's **Rules playground**.
Backups (`backups/`) contain players' e-mail addresses, so they are
written with mode 600.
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
python3 -m unittest discover -s tests -v                         # the bot
cd tools/login && node build_rules.js ../../database.rules.login.json \
  && node test_rules.js ../../database.rules.login.json           # the rules
```
Firebase and Discord are replaced with in-memory fakes (and a local
fake Firebase for the bot login), so everything runs offline in
seconds. The bot tests cover recap, reminder, announcement and
session-date rules, quiet mode, retry on failed sends, change logging,
anomaly detection, maintenance mode, failure alerts, backups and the
bot's login. The rules tests run the generated rules through a small
bundled simulator and cover who can read and write what (players,
guests, outsiders, the admin and the bot).
</details>

<details>
<summary><b>Implementation notes</b></summary>

- Firebase turns sequential numeric keys (names like `"1"`, `"2"`) into
  a JSON array instead of an object — the bot handles both shapes.
- Cloudflare (in front of Discord) rejects requests with no
  `User-Agent` header (HTTP 403, error 1010) — every request sets one.
- Nicknames cannot contain `. $ # [ ] /` (not allowed in Firebase keys);
  e-mail addresses are stored with `,` in place of `.`.
- **Leave** backdates `meta/last_edit_time`, so the next bot run sends
  the recap immediately.
- The bot compares dates in UTC; days roll over at midnight UTC. Only the
  session-reminder time uses `TIMEZONE`.
- **Why not GitHub Actions?** Scheduled workflows aren't guaranteed to
  run on time — runs were sometimes delayed by hours. Fine for a 3-day
  reminder, not for timely recaps, so the earlier Actions workflow and
  Node.js port were dropped in favor of `cron`.
</details>

## Security

- `secrets.env` (real webhook URLs and the bot's password) must never
  enter git history. The Firebase Web API key is not a secret.
- Access is controlled by Firebase Auth and the database rules. The
  admin is whoever you add under `admins/` by hand; nothing in the page
  can grant that.
- Keep two-step verification on for the GM's Google account — it is the
  key to the admin panel.
