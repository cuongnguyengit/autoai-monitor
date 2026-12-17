// autoai-monitor managed artifact client v1
// Local CLI fallback when a harness has disabled its MCP plugin system.
import {homedir} from "node:os";
import {join} from "node:path";
import {fileURLToPath,pathToFileURL} from "node:url";
const root = fileURLToPath(new URL("../../../../",import.meta.url));
const runtime = join(homedir(),".autoai-monitor","artifacts","runtime-0.28.6","monitor.mjs");
if (!["Artifact","ArtifactData","ArtifactComments"].includes(process.argv[2])) throw Error("Unknown tool.");
process.argv.splice(1,1,runtime,root,"monitor-stdin");
await import(pathToFileURL(runtime).href);
