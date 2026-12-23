// Generates database.rules.login.json (Google sign-in; players register themselves with a nickname
// that already exists in the calendar; guests are invited by the GM).
// rules_sim.js evaluates the very same expressions, so the tested rule is the published rule.
//
//   node build_rules.js ../../database.rules.login.json
const fs = require('fs');

const V = "auth != null && auth.token.email_verified === true";
const EK = "auth.token.email.toLowerCase().replace('.', ',')";
const GENTRY = `root.child('guest_invites').child(${EK})`;
// Active guest invitation (the GM added the e-mail address, not expired)
const GUESTENTRY = `(${V}) && ${GENTRY}.child('guest').val() === true && ${GENTRY}.child('valid_until').exists() && ${GENTRY}.child('valid_until').val() > now`;
const ADMIN = `(${V}) && root.child('admins').child(auth.uid).val() === true`;
const BOT = `auth != null && root.child('bots').child(auth.uid).val() === true`;
const PROF = `root.child('players').child(auth.uid)`;
const MYNAME = `${PROF}.child('name').val()`;
// The nickname is really linked to this account (the admin can release it by deleting nicknames/<name>)
const OWNS = `${MYNAME} !== null && root.child('nicknames').child(${MYNAME}).val() === auth.uid`;
const PLAYER = `(${V}) && ${OWNS} && ${PROF}.child('guest').val() !== true`;
const GUESTM = `(${V}) && ${OWNS} && ${PROF}.child('guest').val() === true && ${GENTRY}.child('guest').val() === true && ${GENTRY}.child('valid_until').exists() && ${GENTRY}.child('valid_until').val() > now`;

const DATE_RE = "/^\\d{4}-\\d{2}-\\d{2}$/";
const NAME_RE = "/^[^.$#\\[\\]\\/]{1,20}$/";
const KNOWN = (name) => `root.child('known_names').child(${name}.toLowerCase()).val() === ${name}`;

const rules = {
  rules: {
    ".read": `${ADMIN} || ${BOT}`,
    ".write": false,

    "data": {
      ".read": `(${PLAYER}) || (${GUESTM}) || ${BOT}`,
      "$date": {
        ".validate": `$date.matches(${DATE_RE})`,
        "$name": {
          ".write": `(${ADMIN}) || ((${PLAYER}) && ${MYNAME} === $name)`,
          ".validate": `$name.matches(${NAME_RE}) && (newData.val() === 'free' || newData.val() === 'busy')`
        }
      }
    },

    // Guest marks: only the guest and the admin can see them. Players cannot.
    "guest_marks": {
      "$uid": {
        ".read": `(${V}) && auth.uid === $uid`,
        ".write": `(${ADMIN})`,
        "$date": {
          ".write": `((${GUESTM}) && auth.uid === $uid)`,
          ".validate": `$date.matches(${DATE_RE}) && (newData.val() === 'free' || newData.val() === 'busy')`
        }
      }
    },

    "meta": {
      ".read": `(${PLAYER}) || (${GUESTM}) || ${BOT}`,
      "last_editor": {
        ".write": `(${PLAYER})`,
        ".validate": `newData.isString() && newData.val() === ${MYNAME}`
      },
      "editors": {
        "$name": {
          ".write": `((${PLAYER}) && $name === ${MYNAME}) || ${BOT}`,
          ".validate": `$name.matches(${NAME_RE}) && newData.val() === true`
        }
      },
      "last_edit_time": {
        ".write": `(${PLAYER})`,
        ".validate": `newData.isNumber() && newData.val() <= now`
      },
      "last_notified_edit_time": { ".write": `${BOT}`, ".validate": "newData.isNumber()" },
      "last_reminder_time": { ".write": `${BOT}`, ".validate": "newData.isNumber()" },
      "session_date": {
        ".write": `(${ADMIN})`,
        ".validate": `newData.isString() && newData.val().matches(${DATE_RE})`
      },
      "$other": { ".validate": false }
    },

    "announced": {
      ".read": `${BOT}`,
      "$date": {
        ".write": `(${BOT}) || (${ADMIN})`,
        ".validate": `$date.matches(${DATE_RE}) && newData.val() === true`
      }
    },

    "title": {
      ".read": `(${PLAYER}) || (${GUESTM}) || ${BOT}`,
      ".write": `(${PLAYER}) || (${ADMIN})`,
      ".validate": "newData.isString() && newData.val().length <= 80"
    },

    // Known nicknames (lower case -> canonical spelling). The admin page syncs them from the calendar data.
    // Any signed-in user can check ONE name, but the list cannot be read.
    "known_names": {
      "$k": {
        ".read": `(${V})`,
        ".write": `(${ADMIN})`,
        ".validate": `$k === $k.toLowerCase() && newData.isString() && newData.val().matches(${NAME_RE}) && newData.val().toLowerCase() === $k`
      }
    },

    // Guests: the GM adds an e-mail address in the admin panel. Everyone can only read their own row.
    "guest_invites": {
      "$k": {
        ".read": `(${V}) && $k === ${EK}`,
        ".write": `(${ADMIN})`,
        ".validate": "newData.hasChildren(['guest','valid_until']) && $k.length <= 200",
        "guest": { ".validate": "newData.val() === true" },
        "valid_until": { ".validate": "newData.isNumber()" },
        "$other": { ".validate": false }
      }
    },

    // uid -> nickname + e-mail (+ guest flag). Created once by the user; the admin can delete it.
    "players": {
      "$uid": {
        ".read": `(${V}) && auth.uid === $uid`,
        ".write": `(${ADMIN}) || ((${V}) && auth.uid === $uid && !data.exists())`,
        ".validate": `newData.hasChildren(['name','email']) && root.child('nicknames').child(newData.child('name').val()).val() === $uid && newData.child('email').val() === auth.token.email.toLowerCase() && (!newData.hasChild('guest') || (newData.child('guest').val() === true && (${GUESTENTRY})))`,
        "name": { ".validate": `newData.isString() && newData.val().matches(${NAME_RE})` },
        "email": { ".validate": "newData.isString() && newData.val().length <= 200" },
        "guest": { ".validate": "newData.isBoolean()" },
        "$other": { ".validate": false }
      }
    },

    // nickname -> uid. Player: the name must be known and registration must not be closed.
    // Guest: the name must NOT be a known name. A claimed name is only freed by the admin.
    "nicknames": {
      "$name": {
        ".read": `(${V})`,
        ".write": `(${ADMIN}) || ((${V}) && newData.val() === auth.uid && !${PROF}.exists() && (!data.exists() || data.val() === auth.uid) && ((${KNOWN('$name')} && root.child('settings').child('closed').val() !== true) || ((${GUESTENTRY}) && !root.child('known_names').child($name.toLowerCase()).exists())))`,
        ".validate": `$name.matches(${NAME_RE}) && newData.isString() && newData.val().length <= 128`
      }
    },

    // Admin settings
    "settings": {
      "closed": { ".write": `(${ADMIN})`, ".validate": "newData.isBoolean()" },
      "$other": { ".validate": false }
    },

    "admins": { "$uid": { ".read": `(${V}) && auth.uid === $uid` } },
    "bots": {},

    "$other": { ".validate": false }
  }
};

fs.writeFileSync(process.argv[2] || 'database.rules.json', JSON.stringify(rules, null, 2) + '\n');
console.log('OK');
