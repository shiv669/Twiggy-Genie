import { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const backend = process.env.GENIE_BACKEND_URL ?? "http://127.0.0.1:3001";
const requestHeaders = [
  "accept",
  "authorization",
  "content-type",
  "last-event-id",
  "mcp-protocol-version",
  "mcp-method",
  "mcp-name",
  "mcp-session-id",
  "origin",
];
const responseHeaders = [
  "cache-control",
  "content-type",
  "last-event-id",
  "mcp-protocol-version",
  "mcp-session-id",
  "retry-after",
  "vary",
];
const allowedOrigins = (process.env.MCP_CLIENT_ORIGINS ?? "")
  .split(",")
  .map((origin) => origin.trim())
  .filter(Boolean);

function corsHeaders(origin: string | null) {
  const headers = new Headers();
  if (!origin) return headers;
  if (!allowedOrigins.includes(origin)) return null;
  headers.set("access-control-allow-origin", origin);
  headers.set("access-control-allow-methods", "GET, POST, DELETE, OPTIONS");
  headers.set("access-control-allow-headers", "Accept, Authorization, Content-Type, Last-Event-ID, MCP-Protocol-Version, MCP-Method, MCP-Name, MCP-Session-Id");
  headers.set("access-control-expose-headers", "Last-Event-ID, MCP-Protocol-Version, MCP-Session-Id");
  headers.set("vary", "Origin");
  return headers;
}

async function proxy(request: NextRequest) {
  const cors = corsHeaders(request.headers.get("origin"));
  if (!cors) return new Response(null, { status: 403 });
  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
  if (request.method !== "GET" && request.method !== "POST" && request.method !== "DELETE") {
    cors.set("allow", "GET, POST, DELETE, OPTIONS");
    return new Response(null, { status: 405, headers: cors });
  }

  const headers = new Headers();
  for (const name of requestHeaders) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }

  const target = new URL(`/mcp${request.nextUrl.search}`, backend);
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body: request.method === "POST" ? await request.arrayBuffer() : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(1_220_000),
    });
  } catch {
    return Response.json({ code: "MCP_UNAVAILABLE" }, { status: 503, headers: cors });
  }

  const outgoing = new Headers();
  for (const name of responseHeaders) {
    const value = upstream.headers.get(name);
    if (value !== null) outgoing.set(name, value);
  }
  for (const [name, value] of cors) outgoing.set(name, value);
  outgoing.set("x-accel-buffering", "no");
  return new Response(upstream.body, { status: upstream.status, headers: outgoing });
}

export const GET = proxy;
export const POST = proxy;
export const DELETE = proxy;
export const OPTIONS = proxy;
