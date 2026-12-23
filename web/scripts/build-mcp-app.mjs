import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(web, "..");
const shell = await readFile(path.join(web, "mcp-app", "cart-shell.html"), "utf8");
const bundle = await build({
  entryPoints: [path.join(web, "mcp-app", "cart.ts")],
  bundle: true,
  minify: true,
  write: false,
  format: "iife",
  platform: "browser",
  target: ["es2022"],
});
const script = bundle.outputFiles[0].text.replace(/<\/script/gi, "<\\/script");
const html = shell.replace("__APP_SCRIPT__", () => script);
if (html === shell) throw new Error("MCP App script marker is missing");
const output = path.join(root, "src", "mcp_apps", "cart.html");
await mkdir(path.dirname(output), { recursive: true });
await writeFile(output, html, "utf8");
process.stdout.write(`Built MCP cart resource (${Buffer.byteLength(html)} bytes)\n`);
