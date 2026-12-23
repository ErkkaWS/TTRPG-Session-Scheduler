// Tests for database.rules.login.json, run with the bundled simulator (no dependencies):
//   node build_rules.js ../../database.rules.login.json && node test_rules.js ../../database.rules.login.json
const { Rules } = require('./rules_sim');
const rules = new Rules(process.argv[2] || '../../database.rules.login.json');

const NOW = 1800000000000, DAY = 86400000;
let pass = 0, fail = 0;
const t = (name, got, want) => { if (got === want) pass++; else { fail++; console.log(`FAIL  ${name}  (got ${got}, want ${want})`); } };
const user = (uid, email, verified = true) => ({ uid, token: { email, email_verified: verified } });

const ANN = user('U_ANN', 'Ann@Gmail.com');            // registered player
const BO = user('U_BO', 'bo@gmail.com');               // unregistered Google user; the name 'Bo' is known
const OUTSIDER = user('U_OUT', 'outsider@gmail.com');
const GUEST = user('U_GUEST', 'guest@gmail.com');      // invited by the GM, no nickname yet
const GUEST2 = user('U_GUEST2', 'g2@gmail.com');       // registered guest
const EXPIRED = user('U_EXP', 'expired@gmail.com');    // expired guest invitation
const LEGACY = user('U_LEG', 'legacy@gmail.com');      // row of an older format, grants nothing
const MP = user('U_MP', 'first.last@sub.example.com'); // many dots in the address
const ADMIN = user('U_ADMIN', 'gm@gmail.com');
const BOT = { uid: 'U_BOT', token: { email: 'bot@example.com', email_verified: false } };
const EVIL = user('U_EVIL', 'ann@gmail.com', false);   // same address as Ann, but not verified
const ANON = null;
const D = '2027-02-20';

const DB = {
  guest_invites: {
    'guest@gmail,com': { guest: true, valid_until: NOW + DAY },
    'g2@gmail,com': { guest: true, valid_until: NOW + DAY },
    'expired@gmail,com': { guest: true, valid_until: NOW - 1 },
    'legacy@gmail,com': { old_format: false },
    'first,last@sub,example,com': { guest: true, valid_until: NOW + DAY },
  },
  admins: { U_ADMIN: true }, bots: { U_BOT: true },
  known_names: { ann: 'Ann', bo: 'Bo', dee: 'Dee', cy: 'Cy' },
  players: { U_ANN: { name: 'Ann', email: 'ann@gmail.com' }, U_GUEST2: { name: 'Visitor', email: 'g2@gmail.com', guest: true } },
  nicknames: { Ann: 'U_ANN', Visitor: 'U_GUEST2' },
  data: { [D]: { Ann: 'free', Bo: 'busy' } },
  guest_marks: { U_GUEST2: { [D]: 'free' } },
  meta: { last_editor: 'Ann', last_edit_time: NOW - 1000, editors: { Ann: true }, last_notified_edit_time: NOW - 5000, last_reminder_time: NOW - DAY },
  announced: { '2027-02-13': true }, title: 'Our Campaign',
};
const clone = o => JSON.parse(JSON.stringify(o));
const R = (db, p, a) => rules.read(db, p, a, NOW);
const W = (db, p, v, a) => rules.write(db, p, v, a, NOW);
const C = (db, p, v, a) => rules.commit(db, p, v, a, NOW);

// ---------- READING ----------
for (const [n, a] of [['anonymous', ANON], ['unverified', EVIL]])
  for (const p of ['', 'data', 'meta', 'title', 'known_names/ann', 'nicknames/Ann', 'guest_marks/U_GUEST2'])
    t(`${n}: cannot read ${p || 'root'}`, R(DB, p, a), false);
for (const p of ['', 'data', 'data/' + D, 'meta', 'title', 'guest_marks', 'guest_marks/U_GUEST2', 'guest_invites', 'guest_invites/guest@gmail,com', 'players', 'players/U_ANN', 'known_names', 'nicknames', 'announced', 'settings'])
  t(`outsider (any Google account): cannot read ${p || 'root'}`, R(DB, p, OUTSIDER), false);
t('outsider: can check a single known name', R(DB, 'known_names/bo', OUTSIDER), true);
t('outsider: can check whether a nickname is taken', R(DB, 'nicknames/Ann', OUTSIDER), true);
t('outsider: own guest_invites row', R(DB, 'guest_invites/outsider@gmail,com', OUTSIDER), true);
t('outsider: own admins row', R(DB, 'admins/U_OUT', OUTSIDER), true);
t("outsider: not another user's admins row", R(DB, 'admins/U_ADMIN', OUTSIDER), false);
t('outsider: own players row', R(DB, 'players/U_OUT', OUTSIDER), true);
t('a row of an older format grants no read access', R(DB, 'data', LEGACY), false);
t('player: data', R(DB, 'data', ANN), true);
t('player: meta', R(DB, 'meta', ANN), true);
t('player: title', R(DB, 'title', ANN), true);
t('player: not the root', R(DB, '', ANN), false);
t("player: NOT the guests' marks (single)", R(DB, 'guest_marks/U_GUEST2', ANN), false);
t("player: NOT the guests' marks (whole branch)", R(DB, 'guest_marks', ANN), false);
t('player: not announced', R(DB, 'announced', ANN), false);
t('player: not the guest list', R(DB, 'guest_invites', ANN), false);
t("player: not another user's players row", R(DB, 'players/U_GUEST2', ANN), false);
t('player: not the known_names list', R(DB, 'known_names', ANN), false);
t('player: not the nicknames list', R(DB, 'nicknames', ANN), false);
t('guest: data', R(DB, 'data', GUEST2), true);
t('guest: title', R(DB, 'title', GUEST2), true);
t('guest: own marks', R(DB, 'guest_marks/U_GUEST2', GUEST2), true);
t("guest: not another user's marks", R(DB, 'guest_marks/U_ANN', GUEST2), false);
t('guest: not the whole guest_marks branch', R(DB, 'guest_marks', GUEST2), false);
t('an invited guest without a nickname cannot read data', R(DB, 'data', GUEST), false);
t('many-dot e-mail: own row', R(DB, 'guest_invites/first,last@sub,example,com', MP), true);
t('admin: root', R(DB, '', ADMIN), true);
t('admin: guest marks', R(DB, 'guest_marks/U_GUEST2', ADMIN), true);
t('bot: root', R(DB, '', BOT), true);
{
  const db = clone(DB); db.guest_invites['g2@gmail,com'].valid_until = NOW - 1;
  t('expired guest cannot read data', R(db, 'data', GUEST2), false);
  t('expired guest cannot read own marks via data', R(db, 'data', GUEST2), false);
  const db2 = clone(DB); delete db2.guest_invites['g2@gmail,com'];
  t('removed guest cannot read data', R(db2, 'data', GUEST2), false);
  const db3 = clone(DB); delete db3.nicknames.Ann;
  t('released nickname: the player loses access', R(db3, 'data', ANN), false);
}

// ---------- PLAYER WRITES ----------
t('player: own mark', W(DB, `data/${D}/Ann`, 'busy', ANN), true);
t('player: delete own mark', W(DB, `data/${D}/Ann`, null, ANN), true);
t("player: not under someone else's name", W(DB, `data/${D}/Bo`, 'free', ANN), false);
t('player: invalid value', W(DB, `data/${D}/Ann`, 'maybe', ANN), false);
t('player: invalid date', W(DB, 'data/2027-2-20/Ann', 'free', ANN), false);
t('player: cannot write a whole day', W(DB, `data/${D}`, { Ann: 'free' }, ANN), false);
t('player: cannot wipe the data', W(DB, 'data', null, ANN), false);
t('outsider cannot write data', W(DB, `data/${D}/Outsider`, 'free', OUTSIDER), false);
t("unverified cannot write under Ann's name", W(DB, `data/${D}/Ann`, 'free', EVIL), false);
t('bot cannot write data', W(DB, `data/${D}/Ann`, 'free', BOT), false);
t('player: own last_editor', W(DB, 'meta/last_editor', 'Ann', ANN), true);
t("player: someone else's last_editor", W(DB, 'meta/last_editor', 'Bo', ANN), false);
t('player: own editors entry', W(DB, 'meta/editors/Ann', true, ANN), true);
t("player: someone else's editors entry", W(DB, 'meta/editors/Bo', true, ANN), false);
t('player: last_edit_time TIMESTAMP', W(DB, 'meta/last_edit_time', { '.sv': 'timestamp' }, ANN), true);
t('player: backdated last_edit_time (Leave)', W(DB, 'meta/last_edit_time', NOW - 900000 - 5000, ANN), true);
t('player: last_edit_time in the future', W(DB, 'meta/last_edit_time', NOW + DAY, ANN), false);
for (const p of ['meta/last_notified_edit_time', 'meta/last_reminder_time']) t(`player cannot write ${p}`, W(DB, p, 1, ANN), false);
t('player cannot write session_date', W(DB, 'meta/session_date', '2027-02-20', ANN), false);
t('player cannot write announced', W(DB, 'announced/2027-02-20', true, ANN), false);
t('player: title', W(DB, 'title', 'New', ANN), true);
t('player: title too long', W(DB, 'title', 'x'.repeat(81), ANN), false);
t('player cannot write settings', W(DB, 'settings/closed', true, ANN), false);
t('player cannot write known_names', W(DB, 'known_names/new', 'New', ANN), false);
t('player cannot write guest_invites', W(DB, 'guest_invites/a@b,c', { guest: true, valid_until: NOW + DAY }, ANN), false);
t('player cannot write admins', W(DB, 'admins/U_ANN', true, ANN), false);
t('player cannot write guest_marks', W(DB, `guest_marks/U_ANN/${D}`, 'free', ANN), false);
t('bot: last_notified_edit_time', W(DB, 'meta/last_notified_edit_time', NOW, BOT), true);
t('bot: last_reminder_time', W(DB, 'meta/last_reminder_time', NOW, BOT), true);
t('bot: removing editors', W(DB, 'meta/editors/Ann', null, BOT), true);
t('bot: announced', W(DB, `announced/${D}`, true, BOT), true);
t('bot cannot write session_date', W(DB, 'meta/session_date', '2027-02-20', BOT), false);
t('bot cannot write guest_marks', W(DB, `guest_marks/U_GUEST2/${D}`, 'free', BOT), false);

// ---------- GUEST WRITES ----------
t('guest: own mark goes to guest_marks', W(DB, `guest_marks/U_GUEST2/2027-02-21`, 'busy', GUEST2), true);
t('guest: delete own mark', W(DB, `guest_marks/U_GUEST2/${D}`, null, GUEST2), true);
t("guest: not under another uid", W(DB, `guest_marks/U_ANN/${D}`, 'free', GUEST2), false);
t('guest: invalid value', W(DB, `guest_marks/U_GUEST2/${D}`, 'maybe', GUEST2), false);
t('guest: invalid date', W(DB, 'guest_marks/U_GUEST2/tomorrow', 'free', GUEST2), false);
t('guest: NOT into data', W(DB, `data/${D}/Visitor`, 'free', GUEST2), false);
t("guest: NOT under Ann's name", W(DB, `data/${D}/Ann`, 'free', GUEST2), false);
t('guest: no meta/last_editor', W(DB, 'meta/last_editor', 'Visitor', GUEST2), false);
t('guest: no meta/editors', W(DB, 'meta/editors/Visitor', true, GUEST2), false);
t('guest: no last_edit_time (so no Discord message)', W(DB, 'meta/last_edit_time', { '.sv': 'timestamp' }, GUEST2), false);
t('guest: no title', W(DB, 'title', 'x', GUEST2), false);
{
  const db = clone(DB); db.guest_invites['g2@gmail,com'].valid_until = NOW - 1;
  t('expired guest cannot write', W(db, `guest_marks/U_GUEST2/${D}`, 'free', GUEST2), false);
}

// ---------- PLAYER REGISTRATION (unknown Google account + known name) ----------
{
  const db = clone(DB);
  const prof = { name: 'Bo', email: 'bo@gmail.com' };
  t('claim: known name, canonical spelling', W(db, 'nicknames/Bo', 'U_BO', BO), true);
  t('claim: players row before the nickname is not allowed', W(db, 'players/U_BO', prof, BO), false);
  const d2 = C(db, 'nicknames/Bo', 'U_BO', BO);
  t('claim: players row after the nickname claim', W(d2, 'players/U_BO', prof, BO), true);
  t('claim: players row with the wrong e-mail', W(d2, 'players/U_BO', { name: 'Bo', email: 'other@gmail.com' }, BO), false);
  t('claim: extra field', W(d2, 'players/U_BO', { ...prof, admin: true }, BO), false);
  t('claim: a player cannot flag themselves as a guest', W(d2, 'players/U_BO', { ...prof, guest: true }, BO), false);
  t("claim: not under another uid", W(d2, 'players/U_OUT', prof, BO), false);
  const d3 = C(d2, 'players/U_BO', prof, BO);
  t('claim: registered user reads data', R(d3, 'data', BO), true);
  t('claim: registered user writes own marks', W(d3, `data/${D}/Bo`, 'free', BO), true);
  t('claim: cannot overwrite the profile', W(d3, 'players/U_BO', { name: 'Cy', email: 'bo@gmail.com' }, BO), false);
  t('claim: no second nickname after registering', W(d3, 'nicknames/Cy', 'U_BO', BO), false);
  t('claim: only known names (Someone)', W(db, 'nicknames/Someone', 'U_BO', BO), false);
  t('claim: wrong spelling (bo)', W(db, 'nicknames/bo', 'U_BO', BO), false);
  t('claim: wrong spelling (BO)', W(db, 'nicknames/BO', 'U_BO', BO), false);
  t('claim: Ann is already taken', W(db, 'nicknames/Ann', 'U_BO', BO), false);
  t("claim: not with another user's uid", W(db, 'nicknames/Bo', 'U_OUT', BO), false);
  t('claim: repeating your own claim is fine', W(d2, 'nicknames/Bo', 'U_BO', BO), true);
  t('claim: nobody else can take a claimed name', W(d2, 'nicknames/Bo', 'U_OUT', OUTSIDER), false);
  t('claim: an outsider can take a free known name (Cy)', W(db, 'nicknames/Cy', 'U_OUT', OUTSIDER), true);
  t('claim: unverified cannot', W(db, 'nicknames/Bo', 'U_EVIL', EVIL), false);
  t('claim: anonymous cannot', W(db, 'nicknames/Bo', 'U_BO', ANON), false);
  t('claim: you cannot release your own claim', W(d2, 'nicknames/Bo', null, BO), false);
  const closed = clone(DB); closed.settings = { closed: true };
  t('claim: closed registration blocks it', W(closed, 'nicknames/Bo', 'U_BO', BO), false);
  t('claim: closed registration does not affect registered users', W(closed, `data/${D}/Ann`, 'free', ANN), true);
  const open2 = clone(DB); open2.settings = { closed: false };
  t('claim: closed=false allows it', W(open2, 'nicknames/Bo', 'U_BO', BO), true);
  t('claim: Ann cannot delete her own profile', W(DB, 'players/U_ANN', null, ANN), false);
  t("claim: an older-format row does not help with someone else's uid", W(db, 'nicknames/Bo', 'U_ANN', LEGACY), false);
  t('claim: an older-format row + own uid behaves like any account', W(db, 'nicknames/Dee', 'U_LEG', LEGACY), true);
}

// ---------- GUEST REGISTRATION (new nickname) ----------
{
  const db = clone(DB);
  const prof = { name: 'Guesty', email: 'guest@gmail.com', guest: true };
  t('guest claim: a new name is allowed (invited by the GM)', W(db, 'nicknames/Guesty', 'U_GUEST', GUEST), true);
  const d2 = C(db, 'nicknames/Guesty', 'U_GUEST', GUEST);
  t('guest claim: players row with the guest flag', W(d2, 'players/U_GUEST', prof, GUEST), true);
  t('guest claim: without the flag it is a plain profile (allowed, but then no guest rights)', W(d2, 'players/U_GUEST', { name: 'Guesty', email: 'guest@gmail.com' }, GUEST), true);
  const d3 = C(d2, 'players/U_GUEST', prof, GUEST);
  t('guest claim: reads data', R(d3, 'data', GUEST), true);
  t('guest claim: cannot write data', W(d3, `data/${D}/Guesty`, 'free', GUEST), false);
  t('guest claim: writes to guest_marks', W(d3, `guest_marks/U_GUEST/${D}`, 'free', GUEST), true);
  t('guest claim: an outsider cannot get a new name', W(db, 'nicknames/Guesty', 'U_OUT', OUTSIDER), false);
  t('guest claim: an outsider cannot flag themselves as a guest', W(C(db, 'nicknames/Guesty2', 'U_OUT', OUTSIDER) || db, 'players/U_OUT', { name: 'Guesty2', email: 'outsider@gmail.com', guest: true }, OUTSIDER), false);
  t('guest claim: an expired guest cannot get a name', W(db, 'nicknames/Old', 'U_EXP', EXPIRED), false);
  t('guest claim: an older-format row grants no new name', W(db, 'nicknames/Newbie', 'U_LEG', LEGACY), false);
  t('guest claim: the name cannot belong to someone else already', W(db, 'nicknames/Visitor', 'U_GUEST', GUEST), false);
  t('guest claim: a known name is not available to guests (Cy goes the player route)', W(db, 'nicknames/Cy', 'U_GUEST', GUEST), true);
  t('guest claim: no names over 20 characters', W(db, 'nicknames/' + 'x'.repeat(21), 'U_GUEST', GUEST), false);
}

// ---------- ADMIN ----------
t('admin: add a known name', W(DB, 'known_names/olli', 'Olli', ADMIN), true);
t('admin: known name with non-ASCII letters', W(DB, 'known_names/åke', 'Åke', ADMIN), true);
t('admin: known name key not lower case', W(DB, 'known_names/Olli', 'Olli', ADMIN), false);
t('admin: known name value does not match the key', W(DB, 'known_names/olli', 'Ann', ADMIN), false);
t('admin: known name not a string', W(DB, 'known_names/olli', 5, ADMIN), false);
t('admin: invite a guest', W(DB, 'guest_invites/new@gmail,com', { guest: true, valid_until: NOW + 7 * DAY }, ADMIN), true);
t('admin: guest without valid_until', W(DB, 'guest_invites/new@gmail,com', { guest: true }, ADMIN), false);
t('admin: an older-format row is no longer valid', W(DB, 'guest_invites/new@gmail,com', { old_format: false }, ADMIN), false);
t('admin: extra field', W(DB, 'guest_invites/new@gmail,com', { guest: true, valid_until: NOW + DAY, x: 1 }, ADMIN), false);
t('admin: guest=false', W(DB, 'guest_invites/new@gmail,com', { guest: false, valid_until: NOW + DAY }, ADMIN), false);
t('admin: remove an old row', W(DB, 'guest_invites/legacy@gmail,com', null, ADMIN), true);
t('admin: remove a guest', W(DB, 'guest_invites/g2@gmail,com', null, ADMIN), true);
t('admin: settings closed true', W(DB, 'settings/closed', true, ADMIN), true);
t('admin: settings closed string', W(DB, 'settings/closed', 'yes', ADMIN), false);
t('admin: settings other key', W(DB, 'settings/other', true, ADMIN), false);
t('admin: release a nickname', W(DB, 'nicknames/Ann', null, ADMIN), true);
t('admin: delete a profile', W(DB, 'players/U_ANN', null, ADMIN), true);
t("admin: delete a guest's marks", W(DB, 'guest_marks/U_GUEST2', null, ADMIN), true);
t('admin: correct a mark', W(DB, `data/${D}/Bo`, 'free', ADMIN), true);
t('admin: session_date', W(DB, 'meta/session_date', '2027-02-20', ADMIN), true);
t('admin: session_date wrong format', W(DB, 'meta/session_date', '20.2.2027', ADMIN), false);
t('admin: title', W(DB, 'title', 'GM', ADMIN), true);
t('admin cannot write admins', W(DB, 'admins/U_NEW', true, ADMIN), false);
t('admin cannot write bots', W(DB, 'bots/U_NEW', true, ADMIN), false);
t('admin cannot write junk at the root', W(DB, 'junk', 1, ADMIN), false);
t('admin cannot wipe the root', W(DB, '', null, ADMIN), false);
t('outsider cannot write settings', W(DB, 'settings/closed', true, OUTSIDER), false);
t('outsider cannot write known_names', W(DB, 'known_names/x', 'X', OUTSIDER), false);
t('outsider cannot invite themselves as a guest', W(DB, 'guest_invites/outsider@gmail,com', { guest: true, valid_until: NOW + DAY }, OUTSIDER), false);
t('outsider cannot make themselves admin', W(DB, 'admins/U_OUT', true, OUTSIDER), false);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
