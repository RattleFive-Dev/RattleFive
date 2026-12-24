"use strict";
/* node --expose-internals prove_all.cjs JOBS.jsonl OUT.jsonl */
const fs = require("fs"), { prove } = require("./prover.cjs"), rl = require("readline").createInterface({ input: fs.createReadStream(process.argv[2]) }), out = fs.createWriteStream(process.argv[3]);
const acorn = require("internal/deps/acorn/acorn/dist/acorn"), o = { ecmaVersion: "latest", allowHashBang: true, allowReturnOutsideFunction: true };
const parse = f => { try { return acorn.parse(f.source, { ...o, sourceType: "module" }); } catch { return acorn.parse(f.source, { ...o, sourceType: "script" }); } };
rl.on("line", l => {
  const j = JSON.parse(l); let r;
  try { r = prove(j.files, j.start, (f, x) => (j.leads[f] || {})[x] ?? `loads ${x}, which wasn't followed`); } catch (e) { r = { "": [["the prover broke: " + e.message, 0]] }; }
  // how many functions there are, so that a package of nothing but data isn't counted as if it had some
  let functions = 0;
  for (const f in r) try { const src = j.files[f]; if (src.kind !== "json") (function go(n) { if (!n || typeof n !== "object") return; if (Array.isArray(n)) return n.forEach(go); if (/Function/.test(n.type)) functions++; for (const k in n) if (k !== "loc") go(n[k]); })(parse(src)); } catch { }
  out.write(JSON.stringify({ name: j.name, functions, result: r }) + "\n");
});
