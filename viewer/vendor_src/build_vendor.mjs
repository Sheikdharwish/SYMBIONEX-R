import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "./node_modules/esbuild/lib/main.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const nm = path.join(__dirname, "node_modules");
const outDir = path.resolve(__dirname, "..", "vendor");

function copyFile(src, dst) {
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  fs.copyFileSync(src, dst);
}

function copyDir(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, entry.name);
    const d = path.join(dst, entry.name);
    if (entry.isDirectory()) copyDir(s, d);
    else fs.copyFileSync(s, d);
  }
}

fs.rmSync(outDir, { recursive: true, force: true });
fs.mkdirSync(outDir, { recursive: true });

// 1. Three.js core + essential addons
copyFile(path.join(nm, "three/build/three.module.js"), path.join(outDir, "three/three.module.js"));
copyFile(path.join(nm, "three/build/three.core.js"), path.join(outDir, "three/three.core.js"));
for (const sub of ["controls", "loaders", "lines", "postprocessing", "utils", "environments"]) {
  const srcSub = path.join(nm, "three/examples/jsm", sub);
  if (fs.existsSync(srcSub)) copyDir(srcSub, path.join(outDir, "three/addons", sub));
}

// 2. Spark Gaussian Splat renderer
copyFile(path.join(nm, "@sparkjsdev/spark/dist/spark.module.js"), path.join(outDir, "spark/spark.module.js"));
if (fs.existsSync(path.join(nm, "@sparkjsdev/spark/dist/assets"))) {
  copyDir(path.join(nm, "@sparkjsdev/spark/dist/assets"), path.join(outDir, "spark/assets"));
}

// 3. Recast Navigation (matching recast-navigation-js 0.44.0)
copyFile(path.join(nm, "@recast-navigation/core/dist/index.mjs"), path.join(outDir, "recast/core.mjs"));
copyFile(path.join(nm, "@recast-navigation/generators/dist/index.mjs"), path.join(outDir, "recast/generators.mjs"));
copyFile(path.join(nm, "@recast-navigation/three/dist/index.mjs"), path.join(outDir, "recast/three.mjs"));
copyFile(path.join(nm, "@recast-navigation/wasm/dist/recast-navigation.wasm.js"), path.join(outDir, "recast/recast-navigation.wasm.js"));
copyFile(path.join(nm, "@recast-navigation/wasm/dist/recast-navigation.wasm.wasm"), path.join(outDir, "recast/recast-navigation.wasm.wasm"));
copyFile(path.join(nm, "@recast-navigation/wasm/dist/recast-navigation.wasm-compat.js"), path.join(outDir, "recast/recast-navigation.wasm-compat.js"));

// 4. Fuse.js
copyFile(path.join(nm, "fuse.js/dist/fuse.mjs"), path.join(outDir, "fuse/fuse.mjs"));

// 5. qrcode-generator wrapped cleanly as ESM for offline viewer/qr.html
await esbuild.build({
  entryPoints: [path.join(nm, "qrcode-generator/qrcode.js")],
  bundle: true,
  format: "esm",
  outfile: path.join(outDir, "qrcode/qrcode.mjs"),
});

// 6. Self-contained Web Worker Recast bundle (since module workers don't inherit document importmap)
const workerEntry = path.join(__dirname, "_worker_bundle_entry.mjs");
fs.writeFileSync(
  workerEntry,
  `export * from "@recast-navigation/core";\nexport * from "@recast-navigation/generators";\nexport { default as initRecastWasm } from "@recast-navigation/wasm/wasm-compat";\n`,
  "utf8"
);
await esbuild.build({
  entryPoints: [workerEntry],
  bundle: true,
  format: "esm",
  platform: "browser",
  outfile: path.join(outDir, "recast/recast-worker-bundle.mjs"),
});
fs.unlinkSync(workerEntry);

// 7. Copy Open Source Licenses
const licDir = path.join(outDir, "LICENSES");
fs.mkdirSync(licDir, { recursive: true });
const licenses = [
  ["three.LICENSE", path.join(nm, "three/LICENSE")],
  ["recast-navigation.LICENSE", path.join(nm, "@recast-navigation/core/LICENSE")],
  ["recast-navigation-wasm.LICENSE", path.join(nm, "@recast-navigation/wasm/LICENSE")],
  ["spark.LICENSE", path.join(nm, "@sparkjsdev/spark/LICENSE")],
  ["fuse.js.LICENSE", path.join(nm, "fuse.js/LICENSE")],
  ["qrcode-generator.LICENSE", path.join(nm, "qrcode-generator/README.md")],
];
for (const [name, src] of licenses) {
  if (fs.existsSync(src)) copyFile(src, path.join(licDir, name));
}

console.log("Staged local vendor assets in", outDir);
