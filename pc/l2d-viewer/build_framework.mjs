// Transpiles the Live2D Cubism Web Framework (TypeScript sources) into browser ES modules.
//
//   node build_framework.mjs --src <CubismWebFramework>/src --out work/vendor/framework
//
// Uses Node's own TypeScript transform (node:module stripTypeScriptTypes, mode "transform": enums and
// namespaces too), so no npm package is needed. Then two fixes a bundler would do:
//  * relative imports get a ".js" suffix so a browser can load them;
//  * names imported only as types (interfaces, type aliases) are dropped from import/export lists, because
//    a browser refuses "import { X }" when the module has no runtime export X.
// The framework is Live2D's code (Live2D Open Software License): keep the output out of git (work/ is ignored).
import { stripTypeScriptTypes } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

function arg(name, dflt) {
  const i = process.argv.indexOf("--" + name);
  return i > 0 ? process.argv[i + 1] : dflt;
}

const src = path.resolve(arg("src", ""));
const out = path.resolve(arg("out", path.join(path.dirname(fileURLToPath(import.meta.url)), "work", "vendor", "framework")));
if (!src || !fs.existsSync(path.join(src, "live2dcubismframework.ts"))) {
  console.error("FAIL: --src must be the src folder of CubismWebFramework (it holds live2dcubismframework.ts)");
  process.exit(2);
}

// 1. transpile every file
const mods = new Map(); // abs js path (in out) -> code
function walk(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { walk(p); continue; }
    if (!e.name.endsWith(".ts") || e.name.endsWith(".d.ts")) continue;
    const rel = path.relative(src, p);
    let js = stripTypeScriptTypes(fs.readFileSync(p, "utf8"), { mode: "transform", sourceUrl: rel });
    js = js.replace(/(from\s+|import\s*\(\s*)(['"])(\.{1,2}\/[^'"]+?)\2/g, (m, pre, q, spec) => {
      if (spec.endsWith(".js")) return m;
      const base = path.resolve(path.dirname(p), spec);
      if (fs.existsSync(base + ".ts")) return pre + q + spec + ".js" + q;
      if (fs.existsSync(path.join(base, "index.ts"))) return pre + q + spec + "/index.js" + q;
      return m;
    });
    mods.set(path.join(out, rel.replace(/\.ts$/, ".js")), js);
  }
}
walk(src);

// 2. runtime exports of each module
const ID = "[A-Za-z_$][\\w$]*";
function specNames(list) {
  return list.split(",").map((s) => s.trim()).filter(Boolean).map((s) => {
    const m = s.match(new RegExp("^(" + ID + ")(?:\\s+as\\s+(" + ID + "))?$"));
    return m ? { local: m[1], name: m[2] || m[1], text: s } : null;
  }).filter(Boolean);
}
const exportCache = new Map();
function exportsOf(file, seen = new Set()) {
  if (exportCache.has(file)) return exportCache.get(file);
  if (seen.has(file) || !mods.has(file)) return new Set();
  seen.add(file);
  const code = mods.get(file);
  const names = new Set();
  for (const m of code.matchAll(new RegExp("export\\s+(?:default\\s+)?(?:async\\s+)?(?:class|function\\*?|const|let|var)\\s+(" + ID + ")", "g"))) names.add(m[1]);
  for (const m of code.matchAll(/export\s*\{([^}]*)\}(?!\s*from)/g)) for (const s of specNames(m[1])) names.add(s.name);
  for (const m of code.matchAll(/export\s*\{([^}]*)\}\s*from\s*['"]([^'"]+)['"]/g)) {
    const target = exportsOf(path.resolve(path.dirname(file), m[2]), seen);
    for (const s of specNames(m[1])) if (target.has(s.local)) names.add(s.name);
  }
  for (const m of code.matchAll(/export\s*\*\s*from\s*['"]([^'"]+)['"]/g)) {
    for (const n of exportsOf(path.resolve(path.dirname(file), m[1]), seen)) names.add(n);
  }
  exportCache.set(file, names);
  return names;
}

// 3. drop type-only names from import / re-export lists
let dropped = 0;
for (const [file, code] of mods) {
  const fix = (stmt, kind, list, spec) => {
    if (!spec.startsWith(".")) return stmt;
    const target = path.resolve(path.dirname(file), spec);
    if (!mods.has(target)) return stmt;
    const ex = exportsOf(target);
    const keep = specNames(list).filter((s) => ex.has(s.local));
    dropped += specNames(list).length - keep.length;
    if (!keep.length) return kind === "import" ? "" : "";
    return kind + " { " + keep.map((s) => s.text).join(", ") + " } from '" + spec + "';";
  };
  let js = code.replace(/\bimport\s*\{([^}]*)\}\s*from\s*['"]([^'"]+)['"]\s*;?/g, (m, list, spec) => fix(m, "import", list, spec));
  js = js.replace(/\bexport\s*\{([^}]*)\}\s*from\s*['"]([^'"]+)['"]\s*;?/g, (m, list, spec) => fix(m, "export", list, spec));
  fs.mkdirSync(path.dirname(file), { recursive: true });
  mods.set(file, js);
}
fs.rmSync(out, { recursive: true, force: true });
for (const [file, js] of mods) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, js);
}
console.log("framework: " + mods.size + " modules, " + dropped + " type-only names dropped -> " + out);
