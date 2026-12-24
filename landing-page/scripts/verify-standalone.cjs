"use strict";

const fs = require("fs");
const path = require("path");

const app = path.resolve(process.argv[2] || "");
if (!app || !fs.existsSync(path.join(app, "server.js"))) {
  console.error("Usage: node scripts/verify-standalone.cjs <standalone-app-dir>");
  process.exit(1);
}

module.paths.unshift(path.join(app, "node_modules"));
require("@prisma/client");
require("ldapts");

const engineDir = path.join(app, "node_modules", ".prisma", "client");
const engines = fs.existsSync(engineDir)
  ? fs.readdirSync(engineDir).filter((name) => /query_engine/i.test(name))
  : [];
if (!engines.length) {
  console.error("Prisma query engine is missing");
  process.exit(1);
}

const buildId = [path.join(app, ".next", "BUILD_ID"), path.join(app, ".next-standalone", "BUILD_ID")].find((file) =>
  fs.existsSync(file)
);
if (!buildId) {
  console.error("Next build id is missing");
  process.exit(1);
}
const distDir = path.dirname(buildId);
if (!fs.existsSync(path.join(distDir, "static"))) {
  console.error("Next static files are missing");
  process.exit(1);
}

console.log(`standalone ok (${engines.join(", ")})`);
