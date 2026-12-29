// Builds web/world.js. Needs Node, three 0.168.0 and esbuild 0.25 or later: `npm install` in this folder, then `npm run build`.
import { build } from "esbuild";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
const here = fileURLToPath(new URL(".", import.meta.url)), tail = readFileSync(here + "NOTICE.txt", "utf8").trim();
await build({ absWorkingDir: here, entryPoints: ["main.ts"], bundle: true, minify: true, format: "esm", target: "es2020", outfile: "../web/world.js", legalComments: "none", banner: { js: "/*!\n" + tail + "\n*/" }, nodePaths: process.env.NODE_PATH ? process.env.NODE_PATH.split(";") : [] });
