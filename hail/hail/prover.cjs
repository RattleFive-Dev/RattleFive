"use strict";
/* Hail's prover. It reads JavaScript with the parser that comes inside Node and shows, name by name, that nothing in it can reach outside,
   or says what stands in the way. Nothing it reads is run.

   The claim about a set of files M: loading any file in M, and calling anything in it with any arguments, can't use the network, files,
   other programs or environment variables (reading NODE_ENV aside), unless whoever calls it hands it something that can.

   1. Every free name is in library.json, and is used only in the way written there.
   2. A few properties lead from an ordinary value to something else: `constructor` (which can turn a text into code), `__proto__`, `caller`,
      `arguments`. What they give is called raw here. It may be tested or compared, and never kept, passed on, called or changed.
      The same goes for x[k] when k isn't known to be harmless.
   3. The shared built-ins (Object.prototype and so on) are never a value, so nothing can be hung on them.
   4. In loose mode `this` may be the global object. A set with such code may not use the global names after a dot, or list an object's values. */
const acorn = require("internal/deps/acorn/acorn/dist/acorn");
const L = require("./library.json"), set = s => new Set(s.split(" "));
const VALUES = set(L.values), MADE = set(L.made), HOLDERS = set(L.holders), NUMBERS = set(L.numbers), RAW = set(L.raw), REFUSED = set(L.refused), TIMERS = set(L.timers);
const ONLY = Object.fromEntries(Object.entries(L.only).map(([k, v]) => [k, set(v)]));
const GLOBAL_NAMES = new Set(Object.getOwnPropertyNames(globalThis).filter(k => !["undefined", "NaN", "Infinity", "String", "Number", "Boolean", "Symbol", "BigInt"].includes(k)));
const RISKY = [...RAW, ...REFUSED];
const free = (map, k) => Object.prototype.hasOwnProperty.call(map, k) ? map[k] : undefined;

class Scope {
  constructor(parent, kind) { this.parent = parent; this.kind = kind; this.names = new Map(); }
  add(name, how) { let b = this.names.get(name); if (!b) this.names.set(name, b = { name, safe: true, how, writes: [] }); if (how === "param" || this.parent && this.parent.names.has(name) && this.kind === "function") b.safe = false; return b; }
  find(name) { for (let s = this; s; s = s.parent) { const b = s.names.get(name); if (b) return b; } return null; }
  home() { let s = this; while (s.kind === "block") s = s.parent; return s; }
}
const FUNCS = new Set(["FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"]);
const kids = n => { const out = []; for (const k in n) { if (k === "type" || k === "loc") continue; const v = n[k]; if (Array.isArray(v)) { for (const x of v) if (x && typeof x.type === "string") out.push(x); } else if (v && typeof v.type === "string") out.push(v); } return out; };
const strictStart = body => { for (const s of body) { if (s.type !== "ExpressionStatement" || s.directive === undefined) return false; if (s.directive === "use strict") return true; } return false; };

class File {
  constructor(source, kind) {
    this.stops = []; this.needs = []; this.loose = false; this.timers = false; this.lists = []; this.dotted = []; this.writes = [];
    const opts = { ecmaVersion: "latest", locations: true, allowHashBang: true };
    this.esm = kind === "module";
    if (!this.esm) try { this.tree = acorn.parse(source, { ...opts, sourceType: "script", allowReturnOutsideFunction: true }); } catch (e) { if (kind === "script") throw e; this.esm = true; }
    if (this.esm) this.tree = acorn.parse(source, { ...opts, sourceType: "module" });
    this.scopes = new Map();
    this.top = new Scope(null, "function");
    this.strict = this.esm || strictStart(this.tree.body);
    this.lexical(this.tree.body, this.top);
    for (const n of this.tree.body) this.bind(n, this.top, this.strict);
    this.settle();
    for (const n of this.tree.body) this.see(n, this.top, { strict: this.strict, fn: false });
  }
  stop(why, n) { this.stops.push([why, n && n.loc ? n.loc.start.line : 0]); }

  // ---- which name belongs to which scope
  pattern(p, scope, how, out = []) {
    if (!p) return out;
    switch (p.type) {
      case "Identifier": out.push(scope.add(p.name, how)); break;
      case "ObjectPattern": for (const q of p.properties) this.pattern(q.type === "RestElement" ? q.argument : q.value, scope, how, out); break;
      case "ArrayPattern": for (const q of p.elements) this.pattern(q, scope, how, out); break;
      case "RestElement": this.pattern(p.argument, scope, how, out); break;
      case "AssignmentPattern": this.pattern(p.left, scope, how, out); break;
    }
    return out;
  }
  lexical(body, scope) {
    for (let n of body) {
      if ((n.type === "ExportNamedDeclaration" || n.type === "ExportDefaultDeclaration") && n.declaration) n = n.declaration;
      if (n.type === "VariableDeclaration" && n.kind !== "var") for (const d of n.declarations) this.pattern(d.id, scope, "let");
      if (n.type === "ClassDeclaration" && n.id) scope.add(n.id.name, "class").safe = false;
      if (n.type === "FunctionDeclaration" && n.id) scope.add(n.id.name, "function").safe = false;
      if (n.type === "ImportDeclaration") for (const s of n.specifiers) { const b = scope.add(s.local.name, "import"); b.safe = false; b.space = s.type === "ImportNamespaceSpecifier"; }
    }
  }
  inner(n, scope, kind) { const s = new Scope(scope, kind); this.scopes.set(n, s); return s; }
  write(target, value, scope) {        // remember what is stored in a name
    if (target.type === "Identifier") this.writes.push([target.name, value, scope]);
    else if (target.type !== "MemberExpression") for (const x of this.names(target)) this.writes.push([x, null, scope]);
  }
  names(p) { const s = new Scope(null, "x"); this.pattern(p, s, "x"); return s.names.keys(); }
  bind(n, scope, strict) {
    if (!n) return;
    if (FUNCS.has(n.type)) {
      let at = scope;
      if (n.type === "FunctionExpression" && n.id) { at = this.inner(n.id, scope, "block"); at.add(n.id.name, "function").safe = false; }
      const own = this.inner(n, at, "function"); n.strict = strict || n.body.type === "BlockStatement" && strictStart(n.body.body);
      for (const p of n.params) { this.pattern(p, own, "param"); this.bind(p, own, n.strict); }
      if (n.type !== "ArrowFunctionExpression") own.args = true;
      const body = this.inner(n.body, own, "function");
      if (n.body.type === "BlockStatement") { this.lexical(n.body.body, body); for (const x of n.body.body) this.bind(x, body, n.strict); } else this.bind(n.body, body, n.strict);
      return;
    }
    switch (n.type) {
      case "ClassDeclaration": case "ClassExpression": {
        const s = this.inner(n, scope, "block"); if (n.id) s.add(n.id.name, "class").safe = false;
        this.bind(n.superClass, s, true); for (const m of n.body.body) this.bind(m, s, true); return;
      }
      case "StaticBlock": { const s = this.inner(n, scope, "function"); this.lexical(n.body, s); for (const x of n.body) this.bind(x, s, true); return; }
      case "BlockStatement": case "SwitchStatement": {
        const s = this.inner(n, scope, "block"), body = n.type === "BlockStatement" ? n.body : n.cases.flatMap(c => c.consequent);
        this.lexical(body, s);
        if (!strict) for (const x of body) if (x.type === "FunctionDeclaration" && !x.async && !x.generator) {      // loose mode also gives the function around it this name
          let up = scope, clash = false; while (up.kind === "block") { clash ||= up.names.has(x.id.name); up = up.parent; }
          if (!clash) up.add(x.id.name, "function").safe = false;
        }
        if (n.discriminant) this.bind(n.discriminant, scope, strict);
        for (const c of n.cases || []) this.bind(c.test, s, strict);
        for (const x of body) this.bind(x, s, strict); return;
      }
      case "ForStatement": case "ForInStatement": case "ForOfStatement": {
        const s = this.inner(n, scope, "block"), d = n.type === "ForStatement" ? n.init : n.left;
        if (d && d.type === "VariableDeclaration" && d.kind !== "var") this.lexical([d], s);
        if (n.type !== "ForStatement") { const t = d.type === "VariableDeclaration" ? d.declarations[0].id : d; if (d.type === "VariableDeclaration" && d.kind === "var") this.pattern(t, s.home(), "var"); this.write(t, null, s); }
        for (const x of kids(n)) this.bind(x, s, strict); return;
      }
      case "CatchClause": { const s = this.inner(n, scope, "block"); for (const b of this.pattern(n.param, s, "param")) b.safe = false; this.bind(n.param, s, strict); this.bind(n.body, s, strict); return; }
      case "VariableDeclaration":
        for (const d of n.declarations) {
          const at = n.kind === "var" ? scope.home() : scope;
          if (n.kind === "var") this.pattern(d.id, at, "var");
          if (d.init) this.write(d.id, d.init, scope);
        }
        break;
      case "AssignmentExpression": this.write(n.left, n.operator === "=" ? n.right : n, scope); break;
      case "AssignmentPattern": if (n.left.type === "Identifier") this.writes.push([n.left.name, null, scope]); break;
    }
    for (const x of kids(n)) if (!(n.type === "MemberExpression" && x === n.property && !n.computed)) this.bind(x, scope, strict);
  }
  // a name is "safe" when everything ever stored in it is a number, a fixed harmless text and so on
  settle() {
    for (let again = true; again;) {
      again = false;
      for (const [name, value, scope] of this.writes) { const b = scope.find(name); if (b && b.safe && !(value && this.safe(value, scope))) { b.safe = false; again = true; } }
    }
  }
  safe(n, s) {
    switch (n.type) {
      case "Literal": return typeof n.value === "string" ? !RISKY.includes(n.value) : !n.regex;
      case "TemplateLiteral": return this.harmlessStart(n.quasis[0].value.cooked, n.expressions.length > 0);
      case "Identifier": { const b = s.find(n.name); return b ? b.safe : n.name === "undefined" || n.name === "NaN" || n.name === "Infinity"; }
      case "UnaryExpression": return true;
      case "UpdateExpression": return true;
      case "BinaryExpression": return n.operator !== "+" || n.left.type !== "PrivateIdentifier" && this.starts(n.left, s);
      case "LogicalExpression": return this.safe(n.left, s) && this.safe(n.right, s);
      case "ConditionalExpression": return this.safe(n.consequent, s) && this.safe(n.alternate, s);
      case "SequenceExpression": return this.safe(n.expressions.at(-1), s);
      case "AssignmentExpression": return n.operator === "=" ? this.safe(n.right, s) : n.operator === "+=" ? n.left.type === "Identifier" && this.numeric(n.left, s) : !["&&=", "||=", "??="].includes(n.operator);
      case "CallExpression": return this.numeric(n, s);
    }
    return false;
  }
  harmlessStart(text, more) { return typeof text === "string" && (more ? text !== "" && !RISKY.some(r => r.startsWith(text)) : !RISKY.includes(text)); }
  starts(n, s) {                     // whether n + anything can't spell a risky name
    if (n.type === "Literal" && typeof n.value === "string") return this.harmlessStart(n.value, true);
    if (n.type === "TemplateLiteral") return this.harmlessStart(n.quasis[0].value.cooked, true);
    if (n.type === "BinaryExpression" && n.operator === "+") return this.starts(n.left, s);
    return this.numeric(n, s);
  }
  numeric(n, s) {
    switch (n.type) {
      case "Literal": return typeof n.value === "number";
      case "UpdateExpression": return true;
      case "UnaryExpression": return "+-~".includes(n.operator);
      case "BinaryExpression": return ["-", "*", "/", "%", "**", "|", "&", "^", "<<", ">>", ">>>"].includes(n.operator) || n.operator === "+" && this.numeric(n.left, s) && this.numeric(n.right, s);
      case "ConditionalExpression": return this.numeric(n.consequent, s) && this.numeric(n.alternate, s);
      case "Identifier": { const b = s.find(n.name); if (!b || !b.safe) return false; if (b.asking) return true; b.asking = true; const w = this.writes.filter(([x, , at]) => x === n.name && at.find(x) === b), ok = w.length > 0 && w.every(([, v, at]) => v && this.numeric(v, at)); b.asking = false; return ok; }
      case "AssignmentExpression": return n.operator === "=" ? this.numeric(n.right, s) : n.operator === "+=" ? this.numeric(n.left, s) && this.numeric(n.right, s) : !["&&=", "||=", "??="].includes(n.operator);
      case "CallExpression": { const c = n.callee; return c.type === "Identifier" && !s.find(c.name) && NUMBERS.has(c.name) || c.type === "MemberExpression" && !c.computed && c.object.type === "Identifier" && c.object.name === "Math" && !s.find("Math"); }
    }
    return false;
  }

  // ---- what each name and each dot is used for. `want` is "value", or "test" when only yes/no, a comparison or a text comes of it
  global(n, s) {                     // the built-in that an expression plainly names, such as Object or globalThis.Object
    if (n.type === "Identifier") return s.find(n.name) ? null : n.name;
    if (n.type === "MemberExpression" && !n.computed && n.object.type === "Identifier" && HOLDERS.has(n.object.name) && !s.find(n.object.name)) return n.property.name;
    return null;
  }
  name(name, n, c) {                 // a property read by name
    if (REFUSED.has(name)) this.stop(`uses .${name}`, n);
    this.dotted.push([name, n]);
    return RAW.has(name);
  }
  raw(what, n, want) { if (want !== "test") this.stop(what, n); }
  member(n, s, c, want) {
    const o = n.object, p = n.property;
    if (o.type === "Super") { if (n.computed) this.key(n, s, c, want); else if (this.name(p.name, n, c)) this.raw(`uses .${p.name}`, n, want); return; }
    const g = this.global(o, s);
    let name = n.computed ? p.type === "Literal" && typeof p.value === "string" ? p.value : null : p.type === "PrivateIdentifier" ? "#" : p.name;
    if (g !== null) {
      if (HOLDERS.has(g)) {
        if (name === null || !(VALUES.has(name) || MADE.has(name) || free(ONLY, name))) return this.stop(name === null ? `uses ${g}[...]` : `uses ${g}.${name}`, n);
        return this.named(name, n, s, want);
      }
      const only = free(ONLY, g);
      if (only || MADE.has(g)) {
        if (name === null) return this.stop(`uses ${g}[...]`, n);
        if (only && !only.has(name)) return this.stop(`uses ${g}.${name}`, n);
        if (g === "process" && name === "env") return this.stop("uses process.env", n);          // process.env.NODE_ENV is caught one step up
        if (name === "prototype") return this.raw(`uses ${g}.prototype as a value`, n, want);
        if (g === "Object" && name === "getPrototypeOf") return want === "getPrototypeOf" ? undefined : this.stop("uses Object.getPrototypeOf as a value", n);
        if (g === "Object" && (name === "values" || name === "entries")) this.lists.push(n);
        if (g === "JSON" && name === "parse" && want !== "parse") this.stop("uses JSON.parse with a function", n);
        if (this.name(name, n, c)) this.raw(`uses .${name}`, n, want);
        return;
      }
    }
    // Object.prototype.toString, Array.prototype.slice: one thing out of a shared built-in, to read
    if (o.type === "MemberExpression" && !o.computed && o.property.name === "prototype" && this.global(o.object, s) !== null && (MADE.has(this.global(o.object, s)) || this.global(o.object, s) === "Function")) {
      if (name === null || name === "constructor") return this.stop("uses a shared built-in", n);
      if (this.name(name, n, c)) this.raw(`uses .${name}`, n, want);
      return;
    }
    if (o.type === "MemberExpression" && !o.computed && o.property.name === "env" && this.global(o.object, s) === "process") { if (name !== "NODE_ENV") this.stop("uses process.env", n); return; }
    if (o.type === "MetaProperty" && o.meta.name === "import") { if (name !== "url") this.stop("uses import.meta", n); return; }
    // x.constructor.name is only a text
    this.see(o, s, c, name === "name" ? "test" : "value");
    if (name === null) return this.key(n, s, c, want);
    if (name !== "#" && this.name(name, n, c)) this.raw(`uses .${name}`, n, want);
  }
  key(n, s, c, want) {
    const p = n.property;
    this.see(p, s, c, "test");
    if (this.safe(p, s)) { if (p.type === "Literal" && typeof p.value === "string") this.name(p.value, n, c); return; }
    if (n.object.type === "Identifier" && s.find(n.object.name)?.space) return;
    this.raw("reads a property chosen while it runs", n, want);
  }
  named(name, n, s, want) {          // a free name standing on its own
    if (VALUES.has(name)) { if (TIMERS.has(name)) this.timers = true; if (this.esm && (name === "exports" || name.startsWith("__"))) this.stop(`uses the unknown name ${name}`, n); return; }
    if (MADE.has(name) || name === "Function") return this.raw(`uses ${name} as a value`, n, want);
    this.stop(free(ONLY, name) || HOLDERS.has(name) || name === "require" ? `uses ${name} as a value` : `uses the unknown name ${name}`, n);
  }
  target(p, s, c) {                  // something that is stored into
    switch (p.type) {
      case "Identifier": if (!s.find(p.name)) this.stop(`changes the global name ${p.name}`, p); return;
      case "MemberExpression": {
        const g = this.global(p.object, s);
        if (g === "module" && !p.computed && p.property.name === "exports" && !this.esm) return;
        if (g !== null && !VALUES.has(g)) return this.stop(`changes ${g}`, p);
        if (p.object.type === "Super") { if (p.computed) this.see(p.property, s, c, "test"); return; }
        if (p.object.type === "MemberExpression" && p.object.property.name === "prototype" && !p.object.computed && this.global(p.object.object, s) !== null) return this.stop("changes a shared built-in", p);
        this.see(p.object, s, c);
        if (p.computed) { this.see(p.property, s, c, "test"); if (!this.safe(p.property, s)) this.lists.push(p); } else if (p.property.type !== "PrivateIdentifier") { if (REFUSED.has(p.property.name)) this.stop(`uses .${p.property.name}`, p); this.dotted.push([p.property.name, p]); }
        return;
      }
      case "ObjectPattern":
        for (const q of p.properties) {
          if (q.type === "RestElement") { this.target(q.argument, s, c); continue; }
          if (q.computed) { this.see(q.key, s, c, "test"); if (!this.safe(q.key, s)) this.stop("reads a property chosen while it runs", q); }
          const k = q.computed ? q.key.value : q.key.type === "Identifier" ? q.key.name : String(q.key.value);
          if (typeof k === "string" && this.name(k, q, c)) this.stop(`uses .${k}`, q);
          this.target(q.value, s, c);
        }
        return;
      case "ArrayPattern": for (const q of p.elements) if (q) this.target(q, s, c); return;
      case "RestElement": return this.target(p.argument, s, c);
      case "AssignmentPattern": this.target(p.left, s, c); return this.see(p.right, s, c);
    }
    this.stop("stores somewhere unknown", p);
  }
  need(n, arg) {
    if (arg && arg.type === "Literal" && typeof arg.value === "string") this.needs.push([arg.value, n.loc.start.line]);
    else this.stop("loads a module chosen while it runs", n);
  }
  source(init, s) {                  // const {a, b} = Object.prototype / Object / process: the names are checked, not the whole
    const g = this.global(init, s);
    if (g !== null && MADE.has(g)) return n => (n === "getPrototypeOf" || g === "JSON" && n === "parse" || n === "prototype" || g === "Object" && (n === "values" || n === "entries")) ? "no" : "yes";
    if (init.type === "MemberExpression" && !init.computed && init.property.name === "prototype" && this.global(init.object, s) !== null && MADE.has(this.global(init.object, s))) return n => n === "constructor" ? "no" : "yes";
    return null;
  }
  see(n, s, c, want = "value") {
    if (!n) return;
    if (FUNCS.has(n.type)) {
      const own = this.scopes.get(n), body = this.scopes.get(n.body), arrow = n.type === "ArrowFunctionExpression", d = { strict: n.strict, fn: c.fn || !arrow };
      if (d.fn && !arrow) d.loose = !n.strict; else d.loose = c.loose;
      for (const p of n.params) this.target(p, own, d);
      if (n.body.type === "BlockStatement") for (const x of n.body.body) this.see(x, body, d); else this.see(n.body, body, d);
      return;
    }
    const here = this.scopes.get(n) || s;
    switch (n.type) {
      case "Identifier": {
        if (here.find(n.name)) return;
        if (n.name === "arguments" && c.fn) return;
        return this.named(n.name, n, s, want);
      }
      case "ThisExpression": if (c.loose) this.loose = true; return;
      case "MemberExpression": return this.member(n, s, c, want);
      case "ChainExpression": return this.see(n.expression, s, c, want);
      case "ParenthesizedExpression": return this.see(n.expression, s, c, want);
      case "Literal": case "EmptyStatement": case "DebuggerStatement": case "Super": case "PrivateIdentifier": case "ContinueStatement": case "BreakStatement": case "TemplateElement": return;
      case "MetaProperty": if (n.meta.name === "import") this.stop("uses import.meta", n); return;
      case "ExpressionStatement": return this.see(n.expression, s, c, "test");
      case "CallExpression": case "NewExpression": {
        const f = n.callee, a = n.arguments, spread = a.some(x => x.type === "SpreadElement"), g = this.global(f, s);
        if (g === "require" && f.type === "Identifier" && !this.esm) { if (n.type !== "CallExpression" || a.length !== 1) this.stop("uses require as a value", n); else this.need(n, a[0]); return; }
        let of = "value", args = "value";
        if (f.type === "MemberExpression" && !f.computed) {
          const base = this.global(f.object, s);
          if (base === "JSON" && f.property.name === "parse" && a.length < 2 && !spread) of = "parse";
          if (base === "Object" && f.property.name === "getPrototypeOf") { of = "getPrototypeOf"; if (want !== "test") this.stop("uses Object.getPrototypeOf as a value", n); }
          if (base === "Error" && f.property.name === "captureStackTrace") args = "test";
        }
        if (g !== null && MADE.has(g)) { if (f.type === "MemberExpression" && this.name(f.property.name, f, c)) return; } else this.see(f, s, c, of);
        for (const x of a) this.see(x.type === "SpreadElement" ? x.argument : x, s, c, args);
        return;
      }
      case "ImportExpression": if (n.options) this.stop("loads a module chosen while it runs", n); return this.need(n, n.source);
      case "UnaryExpression":
        if (n.operator === "typeof" && this.global(n.argument, s) !== null) { return; }
        if (n.operator === "delete") { const t = n.argument.type === "ChainExpression" ? n.argument.expression : n.argument; return t.type === "MemberExpression" ? this.target(t, s, c) : this.see(t, s, c, "test"); }
        return this.see(n.argument, s, c, "test");
      case "UpdateExpression": this.target(n.argument, s, c); if (n.argument.type === "MemberExpression") this.see(n.argument, s, c, "test"); return;
      case "BinaryExpression":
        if (n.left.type !== "PrivateIdentifier") this.see(n.left, s, c, n.operator === "instanceof" ? "value" : n.operator === "in" ? "value" : "test");
        return this.see(n.right, s, c, n.operator === "in" ? "value" : n.operator === "instanceof" ? this.global(n.right, s) !== null ? "test" : "value" : "test");
      case "LogicalExpression": this.see(n.left, s, c, n.operator === "&&" ? "test" : want); return this.see(n.right, s, c, want);
      case "ConditionalExpression": this.see(n.test, s, c, "test"); this.see(n.consequent, s, c, want); return this.see(n.alternate, s, c, want);
      case "SequenceExpression": n.expressions.forEach((x, i) => this.see(x, s, c, i < n.expressions.length - 1 ? "test" : want)); return;
      case "TemplateLiteral": for (const x of n.expressions) this.see(x, s, c, "test"); return;
      case "TaggedTemplateExpression": this.see(n.tag, s, c); for (const x of n.quasi.expressions) this.see(x, s, c); return;
      case "AssignmentExpression": {
        if (n.operator === "=") { this.target(n.left, s, c); return this.see(n.right, s, c); }
        const logic = ["&&=", "||=", "??="].includes(n.operator);
        this.target(n.left, s, c); if (n.left.type === "MemberExpression") this.see(n.left, s, c, logic && n.operator !== "&&=" ? want : "test");
        return this.see(n.right, s, c, logic ? "value" : "test");
      }
      case "VariableDeclaration":
        for (const d of n.declarations) {
          const from = d.init && d.id.type === "ObjectPattern" && this.source(d.init, s);
          if (from && d.id.properties.every(q => q.type !== "RestElement" && !q.computed)) { for (const q of d.id.properties) if (from(q.key.name ?? String(q.key.value)) === "no") this.stop(`uses .${q.key.name}`, q); this.target(d.id, here, c); continue; }
          this.target(d.id, here, c); this.see(d.init, s, c);
        }
        return;
      case "ClassDeclaration": case "ClassExpression":
        this.see(n.superClass, here, c, n.superClass && this.global(n.superClass, here) !== null && this.global(n.superClass, here) !== "Function" ? "test" : "value");
        for (const m of n.body.body) {
          if (m.type === "StaticBlock") { const b = this.scopes.get(m); for (const x of m.body) this.see(x, b, { strict: true, fn: true, loose: false }); continue; }
          if (m.computed) this.see(m.key, here, { ...c, strict: true }, "test");
          this.see(m.value, here, { strict: true, fn: true, loose: false });
        }
        return;
      case "ObjectExpression":
        for (const p of n.properties) { if (p.type === "SpreadElement") { this.see(p.argument, s, c); continue; } if (p.computed) this.see(p.key, s, c, "test"); this.see(p.value, s, c); }
        return;
      case "IfStatement": case "WhileStatement": case "DoWhileStatement": this.see(n.test, s, c, "test"); this.see(n.consequent || n.body, s, c); return this.see(n.alternate, s, c);
      case "ForStatement": if (n.init) n.init.type === "VariableDeclaration" ? this.see(n.init, here, c) : this.see(n.init, here, c, "test"); this.see(n.test, here, c, "test"); this.see(n.update, here, c, "test"); return this.see(n.body, here, c);
      case "ForInStatement": case "ForOfStatement":
        if (n.left.type === "VariableDeclaration") { this.target(n.left.declarations[0].id, here, c); if (n.left.declarations[0].init) this.see(n.left.declarations[0].init, here, c); } else this.target(n.left, here, c);
        this.see(n.right, here, c); return this.see(n.body, here, c);
      case "SwitchStatement": this.see(n.discriminant, s, c, "test"); for (const k of n.cases) { this.see(k.test, here, c, "test"); for (const x of k.consequent) this.see(x, here, c); } return;
      case "CatchClause": if (n.param) this.target(n.param, here, c); return this.see(n.body, here, c);
      case "LabeledStatement": return this.see(n.body, s, c);
      case "WithStatement": return this.stop("uses with", n);
      case "ImportDeclaration": this.needs.push([n.source.value, n.loc.start.line]); return;
      case "ExportAllDeclaration": this.needs.push([n.source.value, n.loc.start.line]); return;
      case "ExportNamedDeclaration": if (n.source) { this.needs.push([n.source.value, n.loc.start.line]); return; } return this.see(n.declaration, s, c);
      case "ExportDefaultDeclaration": return this.see(n.declaration, s, c);
      case "BlockStatement": for (const x of n.body) this.see(x, here, c); return;
      case "Program": case "ArrayExpression": case "SpreadElement": case "ReturnStatement": case "ThrowStatement": case "AwaitExpression": case "YieldExpression": case "TryStatement":
        for (const x of kids(n)) this.see(x, here, c); return;
    }
    this.stop(`has ${n.type}, which isn't handled`, n);
  }
}

/* files: {name: {source, kind}}. resolve(name, asked) gives another file's name, true for a trusted module, or a text saying why not. */
function prove(files, start, resolve) {
  const found = new Map(), todo = [...start];
  while (todo.length) {
    const name = todo.pop(); if (found.has(name)) continue;
    const f = files[name]; let m;
    if (f.kind === "json") { found.set(name, { stops: [], needs: [], dotted: [], lists: [] }); continue; }
    try { m = new File(f.source, f.kind); } catch (e) { if (!(e instanceof SyntaxError || e instanceof RangeError)) throw e; found.set(name, { stops: [["can't be parsed", 0]], needs: [], dotted: [], lists: [] }); continue; }
    found.set(name, m); m.uses = [];
    for (const [asked, line] of m.needs) { const r = resolve(name, asked); if (r === true) continue; if (Array.isArray(r)) { m.uses.push(...r); todo.push(...r); } else m.stops.push([r, line]); }
  }
  const all = [...found.values()], loose = all.some(m => m.loose), timers = all.some(m => m.timers);
  for (const m of all) {
    if (loose || timers) for (const n of m.lists) if (n.type === "MemberExpression" && !(timers && !loose && n.computed)) m.stops.push([loose ? "lists or changes properties by chosen names, in loose mode" : "lists an object's values next to a timer", n.loc.start.line]);
    if (loose) for (const [name, n] of m.dotted) if (GLOBAL_NAMES.has(name)) m.stops.push([`uses .${name} in loose mode`, n.loc.start.line]);
  }
  return Object.fromEntries([...found].map(([k, m]) => [k, m.stops]));
}
module.exports = { prove, GLOBAL_NAMES };
