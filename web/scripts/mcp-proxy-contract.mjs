import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(here, "..");
let captured = null;
const upstream = createServer(async (request, response) => {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  captured = { method: request.method, headers: request.headers, body: Buffer.concat(chunks).toString() };
  if (request.url === "/api/eval/token") {
    response.writeHead(200, { "content-type": "application/json" });
    response.end('{"token":"synthetic-eval-token"}');
    return;
  }
  if (request.url === "/ready") {
    response.writeHead(200, { "content-type": "application/json" });
    response.end('{"status":"ready"}');
    return;
  }

  if (!request.headers.authorization) {
    response.writeHead(401, { "content-type": "application/json" });
    response.end('{"code":"UNAUTHORIZED"}');
    return;
  }
  if (request.method === "GET") {
    response.writeHead(200, {
      "content-type": "text/event-stream",
      "cache-control": "no-cache",
      "mcp-session-id": "contract-session",
      "mcp-protocol-version": "2025-11-25",
    });
    response.flushHeaders();
    response.write("event: message\ndata: first\n\n");
    setTimeout(() => response.end("event: message\ndata: second\n\n"), 350);
    return;
  }
  if (request.method === "DELETE") {
    response.writeHead(204, { "mcp-session-id": "contract-session" });
    response.end();
    return;
  }
  response.writeHead(200, {
    "content-type": "application/json",
    "mcp-session-id": "contract-session",
    "mcp-protocol-version": request.headers["mcp-protocol-version"] ?? "2025-11-25",
  });
  response.end('{"jsonrpc":"2.0","id":1,"result":{"ok":true}}');
});

upstream.listen(0, "127.0.0.1");
await once(upstream, "listening");
const upstreamPort = upstream.address().port;
const reserve = createServer();
reserve.listen(0, "127.0.0.1");
await once(reserve, "listening");
const webPort = reserve.address().port;
await new Promise((resolve) => reserve.close(resolve));

const nextBin = path.join(webRoot, "node_modules", "next", "dist", "bin", "next");
const app = spawn(process.execPath, [nextBin, "start", "-p", String(webPort)], {
  cwd: webRoot,
  env: {
    ...process.env,
    GENIE_BACKEND_URL: `http://127.0.0.1:${upstreamPort}`,
    MCP_CLIENT_ORIGINS: "https://client.example",
  },
  stdio: "ignore",
});

try {
  const origin = `http://127.0.0.1:${webPort}`;
  let ready = false;
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try {
      const response = await fetch(`${origin}/mcp`, { headers: { authorization: "Bearer synthetic-contract-token" } });
      if (response.status === 200) ready = true;
    } catch {}
    if (ready) break;
    if (app.exitCode !== null) throw new Error("Next server exited before readiness");
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  assert.equal(ready, true, "Next standalone server became ready");
  const health = await fetch(`${origin}/health`);
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { status: "ok" });
  const readiness = await fetch(`${origin}/ready`);
  assert.equal(readiness.status, 200);
  assert.deepEqual(await readiness.json(), { status: "ready" });

  const profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}';
  const evaluation = await fetch(`${origin}/api/eval/token`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: profile,
  });
  assert.equal(evaluation.status, 200, "anonymous evaluator request without Origin reaches backend");
  assert.deepEqual(await evaluation.json(), { token: "synthetic-eval-token" });
  assert.equal(captured.headers.authorization, undefined, "evaluation proxy does not require or invent a bearer token");
  assert.equal(captured.body, profile);

  const body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}';
  const post = await fetch(`${origin}/mcp?contract=1`, {
    method: "POST",
    headers: {
      authorization: "Bearer synthetic-contract-token",
      accept: "application/json, text/event-stream",
      "content-type": "application/json",
      origin: "https://client.example",
      "mcp-protocol-version": "2025-11-25",
      "mcp-method": "initialize",
      "mcp-session-id": "prior-session",
      "last-event-id": "event-7",
    },
    body,
  });
  assert.equal(post.status, 200);
  assert.equal(post.headers.get("mcp-session-id"), "contract-session");
  assert.equal(post.headers.get("mcp-protocol-version"), "2025-11-25");
  assert.equal((await post.text()).includes('"ok":true'), true);
  assert.equal(captured.method, "POST");
  assert.equal(captured.body, body);
  for (const [name, value] of [
    ["authorization", "Bearer synthetic-contract-token"],
    ["accept", "application/json, text/event-stream"],
    ["content-type", "application/json"],
    ["origin", "https://client.example"],
    ["mcp-protocol-version", "2025-11-25"],
    ["mcp-method", "initialize"],
    ["mcp-session-id", "prior-session"],
    ["last-event-id", "event-7"],
  ]) assert.equal(captured.headers[name], value, `${name} preserved upstream`);

  const modern = await fetch(`${origin}/mcp`, {
    method: "POST",
    headers: {
      authorization: "Bearer synthetic-contract-token",
      accept: "application/json, text/event-stream",
      "content-type": "application/json",
      "mcp-protocol-version": "2026-07-28",
      "mcp-method": "initialize",
    },
    body,
  });
  assert.equal(modern.status, 200);
  assert.equal(modern.headers.get("mcp-protocol-version"), "2026-07-28");

  const preflight = await fetch(`${origin}/mcp`, {
    method: "OPTIONS",
    headers: {
      origin: "https://client.example",
      "access-control-request-method": "POST",
      "access-control-request-headers": "authorization,mcp-method,mcp-name,mcp-session-id",
    },
  });
  assert.equal(preflight.status, 204);
  assert.equal(preflight.headers.get("access-control-allow-origin"), "https://client.example");
  assert.match(preflight.headers.get("access-control-allow-headers"), /MCP-Method/i);
  assert.match(preflight.headers.get("access-control-allow-headers"), /MCP-Name/i);
  const deniedOrigin = await fetch(`${origin}/mcp`, { method: "OPTIONS", headers: { origin: "https://unlisted.example" } });
  assert.equal(deniedOrigin.status, 403, "unlisted browser origins are rejected");

  const streamStarted = Date.now();
  const stream = await fetch(`${origin}/mcp`, {
    headers: { authorization: "Bearer synthetic-contract-token", accept: "text/event-stream" },
  });
  assert.equal(stream.headers.get("content-type"), "text/event-stream");
  const reader = stream.body.getReader();
  const firstChunk = await reader.read();
  assert.equal(new TextDecoder().decode(firstChunk.value).includes("first"), true);
  assert.ok(Date.now() - streamStarted < 300, "first SSE chunk arrives before upstream completion");
  const rest = await reader.read();
  assert.equal(new TextDecoder().decode(rest.value).includes("second"), true);

  const missingAuth = await fetch(`${origin}/mcp`, { method: "POST", headers: { "content-type": "application/json" }, body });
  assert.equal(missingAuth.status, 401, "upstream authorization failure is preserved");
  const remove = await fetch(`${origin}/mcp`, {
    method: "DELETE",
    headers: { authorization: "Bearer synthetic-contract-token", "mcp-session-id": "contract-session" },
  });
  assert.equal(remove.status, 204, "session DELETE is forwarded");
  assert.equal(captured.method, "DELETE");
  assert.equal(captured.headers["mcp-session-id"], "contract-session");

  process.stdout.write("HTTP proxy contract passed: health/readiness, evaluation token, MCP POST/SSE/session headers/DELETE and exact-origin CORS.\n");
} finally {
  app.kill();
  await new Promise((resolve) => upstream.close(resolve));
}
