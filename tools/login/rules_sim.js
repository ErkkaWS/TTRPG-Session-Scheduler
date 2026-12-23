// A small Firebase Realtime Database rules simulator (no dependencies).
// It evaluates the real expressions of a rules file (.read/.write/.validate).
// Modelled semantics: .read/.write cascade downwards (the first true wins),
// .validate does not cascade but runs for the ancestors and all descendants of the written path,
// root = state BEFORE the write, newData = state AFTER the write, String.replace replaces ALL occurrences.
// It exists because the official emulator needs a download and a JVM; use the Rules playground in the
// Firebase console for a final sanity check.
const fs = require('fs');

String.prototype.matches = function (re) {
  return new RegExp('^(?:' + re.source + ')$').test(String(this));
};

class Snap {
  constructor(v) { this.v = v === undefined ? null : v; }
  child(p) {
    let cur = this.v;
    for (const k of String(p).split('/')) {
      if (cur === null || typeof cur !== 'object' || !(k in cur)) return new Snap(null);
      cur = cur[k];
    }
    return new Snap(cur);
  }
  val() { return this.v; }
  exists() { return this.v !== null; }
  hasChild(k) { return this.child(k).exists(); }
  hasChildren(arr) {
    if (this.v === null || typeof this.v !== 'object') return false;
    if (!arr) return Object.keys(this.v).length > 0;
    return arr.every(k => k in this.v);
  }
  isString() { return typeof this.v === 'string'; }
  isNumber() { return typeof this.v === 'number'; }
  isBoolean() { return typeof this.v === 'boolean'; }
}

const clone = o => (o === null || o === undefined) ? null : JSON.parse(JSON.stringify(o));

function getAt(root, segs) {
  let cur = root;
  for (const s of segs) {
    if (cur === null || typeof cur !== 'object' || !(s in cur)) return null;
    cur = cur[s];
  }
  return cur === undefined ? null : cur;
}

function prune(o) {
  if (o === null || typeof o !== 'object') return o;
  for (const k of Object.keys(o)) {
    o[k] = prune(o[k]);
    if (o[k] === null || (typeof o[k] === 'object' && Object.keys(o[k]).length === 0)) delete o[k];
  }
  return Object.keys(o).length ? o : null;
}

function applyWrite(root, segs, value) {
  const r = clone(root) || {};
  if (segs.length === 0) return prune(clone(value));
  let cur = r;
  for (let i = 0; i < segs.length - 1; i++) {
    if (cur[segs[i]] === null || typeof cur[segs[i]] !== 'object') cur[segs[i]] = {};
    cur = cur[segs[i]];
  }
  if (value === null) delete cur[segs[segs.length - 1]];
  else cur[segs[segs.length - 1]] = clone(value);
  return prune(r);
}

function resolveSV(v, now) {
  if (v && typeof v === 'object') {
    if (v['.sv'] === 'timestamp') return now;
    const o = {};
    for (const k of Object.keys(v)) o[k] = resolveSV(v[k], now);
    return o;
  }
  return v;
}

class Rules {
  constructor(file) {
    this.tree = JSON.parse(fs.readFileSync(file, 'utf8')).rules;
    this.cache = new Map();
  }

  fn(expr) {
    if (typeof expr === 'boolean') return () => expr;
    if (!this.cache.has(expr)) {
      const js = expr.replace(/\.replace\(/g, '.replaceAll(');
      this.cache.set(expr, new Function('ctx', `with(ctx){ return (${js}); }`));
    }
    return this.cache.get(expr);
  }

  ev(expr, ctx) {
    try { return this.fn(expr)(ctx) === true; } catch (e) { return false; }
  }

  child(node, key) {
    if (node === undefined || node === null) return null;
    if (Object.prototype.hasOwnProperty.call(node, key) && !key.startsWith('.') && !key.startsWith('$')) return [node[key], null];
    const w = Object.keys(node).find(k => k.startsWith('$'));
    if (w) return [node[w], w];
    return null;
  }

  ctx(db, newRoot, auth, now, vars, segs) {
    return Object.assign({
      auth: auth || null, now,
      root: new Snap(db),
      data: new Snap(getAt(db, segs)),
      newData: new Snap(getAt(newRoot, segs)),
    }, vars);
  }

  can(db, op, path, auth, now, newRoot = null) {
    const segs = path.split('/').filter(Boolean);
    let node = this.tree, vars = {};
    const key = op === 'read' ? '.read' : '.write';
    for (let i = 0; ; i++) {
      if (node[key] !== undefined && this.ev(node[key], this.ctx(db, newRoot, auth, now, vars, segs.slice(0, i)))) return true;
      if (i === segs.length) return false;
      const c = this.child(node, segs[i]);
      if (!c) return false;
      if (c[1]) vars = Object.assign({}, vars, { [c[1]]: segs[i] });
      node = c[0];
    }
  }

  validateSubtree(node, vars, segs, db, newRoot, auth, now) {
    const nv = getAt(newRoot, segs);
    if (nv === null) return true; // deleting skips validation
    if (node['.validate'] !== undefined && !this.ev(node['.validate'], this.ctx(db, newRoot, auth, now, vars, segs))) return false;
    if (typeof nv === 'object') {
      for (const k of Object.keys(nv)) {
        const c = this.child(node, k);
        if (!c) continue; // no rule -> allowed
        const v2 = c[1] ? Object.assign({}, vars, { [c[1]]: k }) : vars;
        if (!this.validateSubtree(c[0], v2, segs.concat(k), db, newRoot, auth, now)) return false;
      }
    }
    return true;
  }

  // Write: returns true if allowed
  write(db, path, value, auth, now) {
    const segs = path.split('/').filter(Boolean);
    const newVal = value === null ? null : resolveSV(value, now);
    const newRoot = applyWrite(db, segs, newVal);
    if (!this.can(db, 'write', path, auth, now, newRoot)) return false;
    // validation: from the root along the written path into the subtree
    let node = this.tree, vars = {};
    for (let i = 0; i <= segs.length; i++) {
      const cur = segs.slice(0, i);
      if (getAt(newRoot, cur) !== null && node['.validate'] !== undefined &&
          !this.ev(node['.validate'], this.ctx(db, newRoot, auth, now, vars, cur))) return false;
      if (i === segs.length) break;
      const c = this.child(node, segs[i]);
      if (!c) { return true; } // no rule below this point
      if (c[1]) vars = Object.assign({}, vars, { [c[1]]: segs[i] });
      node = c[0];
    }
    // descendants
    const nv = getAt(newRoot, segs);
    if (nv !== null && typeof nv === 'object') {
      for (const k of Object.keys(nv)) {
        const c = this.child(node, k);
        if (!c) continue;
        const v2 = c[1] ? Object.assign({}, vars, { [c[1]]: k }) : vars;
        if (!this.validateSubtree(c[0], v2, segs.concat(k), db, newRoot, auth, now)) return false;
      }
    }
    return true;
  }

  read(db, path, auth, now) { return this.can(db, 'read', path, auth, now); }

  // Also writes to the database if allowed (for stateful tests)
  commit(db, path, value, auth, now) {
    if (!this.write(db, path, value, auth, now)) return null;
    const segs = path.split('/').filter(Boolean);
    return applyWrite(db, segs, value === null ? null : resolveSV(value, now));
  }
}

module.exports = { Rules, applyWrite };
