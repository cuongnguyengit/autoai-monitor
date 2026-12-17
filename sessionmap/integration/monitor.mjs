// Local only. One namespace per resolved project, shared by both harnesses and Monitor.
import {createHash} from "node:crypto";
import {lstatSync, readFileSync, realpathSync} from "node:fs";
import {join} from "node:path";
import {fileURLToPath} from "node:url";

const root = realpathSync(process.argv.splice(2, 1)[0]);
const norm = s => process.platform === "win32" ? s.toLowerCase() : s;
const key = createHash("sha256").update(norm(root)).digest("hex").slice(0, 24);
const profile = join(fileURLToPath(new URL("../projects/", import.meta.url)), key);
const settings = JSON.parse(readFileSync(join(profile, "profile.json"), "utf8"));
if (norm(settings.root) !== norm(root) || !Number.isInteger(settings.port) ||
    settings.port < 1024 || settings.port > 65535) throw Error("Unexpected artifact profile.");
for (const folder of [join(root,"artifacts"),join(root,"outputs"),join(root,"outputs","agent-artifacts")]) {
  const stat = lstatSync(folder,{throwIfNoEntry:false});
  if (stat && (!stat.isDirectory() || stat.isSymbolicLink() || norm(realpathSync(folder)) !== norm(folder)))
    throw Error("Open Artifacts requires local output directories.");
}
process.chdir(root);
for (const key of Object.keys(process.env)) {
  if (/^OPEN_ARTIFACTS?_/.test(key)) delete process.env[key];
}
Object.assign(process.env, {
  OPEN_ARTIFACTS_HOME: join(profile,"library"),
  OPEN_ARTIFACTS_RUNTIME_UPDATE: "off",
  OPEN_ARTIFACTS_BROWSER: "off",
  OPEN_ARTIFACTS_PORT: String(settings.port),
});
if (process.argv[2] === "monitor-stdin") {
  const command = {Artifact:"artifact",ArtifactData:"data",ArtifactComments:"comments"}[process.argv[3] || "Artifact"];
  if (typeof command !== "string") throw Error("Unknown tool.");
  const payload = JSON.parse(readFileSync(0, "utf8").replace(/^\uFEFF/, ""));
  if (typeof payload?.action !== "string") throw Error("Supply a single JSON action.");
  process.argv.splice(2, Infinity, command, JSON.stringify(payload));
}
await import("./node_modules/@openartifactsai/cli/scripts/open-artifacts.mjs");
