"use strict";
/* node --no-lazy --print-bytecode --print-bytecode-filter=* --experimental-vm-modules compile.cjs JOB.json
   Has V8 compile each file, which prints the instructions Node would follow. Compiling runs nothing. */
const vm = require("vm"), fs = require("fs");
const files = JSON.parse(fs.readFileSync(process.argv[2], "utf8")), told = [];
const script = s => new vm.Script("(function(){" + s.replace(/^#!.*/, "") + "\n})"), mod = s => new vm.SourceTextModule(s.replace(/^#!.*/, ""));
script("1"); mod("1").moduleRequests; try { script("}"); } catch { } try { mod("}"); } catch { }
new vm.Script("function __HAIL_BEGIN__(){}");
files.forEach((f, i) => {
  new vm.Script(`function __HAIL_FILE_${i}__(){}`);
  let how = "script", asks = [];
  try { if (f.kind === "module") throw 0; script(f.source); } catch (e) {
    if (f.kind === "script") { told.push([i, "broken", []]); return; }
    new vm.Script(`function __HAIL_FILE_${i}__(){}`);                  // start that file again, as a module
    try { const m = mod(f.source); how = "module"; asks = m.moduleRequests.map(r => r.specifier); } catch { how = "broken"; }
  }
  told.push([i, how, asks]);
});
new vm.Script("function __HAIL_END__(){}");
fs.writeFileSync(process.argv[3], JSON.stringify(told));
