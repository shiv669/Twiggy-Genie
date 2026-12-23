import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const cookieName = "twiggy_session";
const backend = process.env.GENIE_BACKEND_URL ?? "http://127.0.0.1:3001";

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  if (!path.length || path.some((part) => part === ".." || part.includes("\\"))) {
    return NextResponse.json({ code: "NOT_FOUND" }, { status: 404 });
  }
  const route = path.join("/");
  const mutation = request.method !== "GET" && request.method !== "HEAD";
  const scheme = request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim() ?? request.nextUrl.protocol.slice(0, -1);
  const expectedOrigin = process.env.WEB_ORIGIN ?? `${scheme}://${request.headers.get("host")}`;
  if (mutation && route !== "eval/token" && request.headers.get("origin") !== expectedOrigin) {
    return NextResponse.json({ code: "ORIGIN_REJECTED" }, { status: 403 });
  }

  const jar = await cookies();
  const token = jar.get(cookieName)?.value;
  if (route === "session" && request.method === "GET") {
    if (!token) return NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 });
    return upstreamJson("/api/profile", "GET", token);
  }
  if ((route === "auth/login" || route === "auth/register") && request.method === "POST") {
    let body: string;
    try {
      body = await request.text();
      if (body.length > 16000) return NextResponse.json({ code: "REQUEST_TOO_LARGE" }, { status: 413 });
      JSON.parse(body);
    } catch {
      return NextResponse.json({ code: "INVALID_REQUEST" }, { status: 400 });
    }
    const response = await fetch(`${backend}/api/${route}`, {
      method: "POST", headers: { "content-type": "application/json" }, body, cache: "no-store", signal: AbortSignal.timeout(20000),
    }).catch(() => null);
    if (!response) return NextResponse.json({ code: "SERVICE_UNAVAILABLE" }, { status: 503 });
    const value = await response.json().catch(() => ({ code: "INVALID_BACKEND_RESPONSE" }));
    if (!response.ok || typeof value.token !== "string") return NextResponse.json(value, { status: response.status });
    const answer = NextResponse.json({ authenticated: true });
    answer.cookies.set(cookieName, value.token, {
      httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict", path: "/", maxAge: 86400,
    });
    return answer;
  }
  if (route === "auth/logout" && request.method === "POST") {
    if (token) await fetch(`${backend}/api/auth/logout`, {
      method: "POST", headers: { authorization: `Bearer ${token}` }, cache: "no-store", signal: AbortSignal.timeout(10000),
    }).catch(() => null);
    const answer = NextResponse.json({ status: "LOGGED_OUT" });
    answer.cookies.set(cookieName, "", { httpOnly: true, secure: process.env.NODE_ENV === "production",
      sameSite: "strict", path: "/", maxAge: 0 });
    return answer;
  }
  if (route === "eval/token" && request.method === "POST") {
    let body: string;
    try {
      body = await request.text();
      if (body.length > 16000) return NextResponse.json({ code: "REQUEST_TOO_LARGE" }, { status: 413 });
      JSON.parse(body);
    } catch {
      return NextResponse.json({ code: "INVALID_REQUEST" }, { status: 400 });
    }
    const response = await fetch(`${backend}/api/eval/token`, {
      method: "POST", headers: { "content-type": "application/json" }, body,
      cache: "no-store", signal: AbortSignal.timeout(20000),
    }).catch(() => null);
    if (!response) return NextResponse.json({ code: "SERVICE_UNAVAILABLE" }, { status: 503 });
    const value = await response.json().catch(() => ({ code: "INVALID_BACKEND_RESPONSE" }));
    return NextResponse.json(value, { status: response.status, headers: { "cache-control": "no-store" } });
  }
  if (!token) return NextResponse.json({ code: "UNAUTHORIZED" }, { status: 401 });

  const headers = new Headers();
  headers.set("authorization", `Bearer ${token}`);
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const lastId = request.headers.get("last-event-id");
  if (lastId) headers.set("last-event-id", lastId);
  const target = new URL(`/api/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`, backend);
  const response = await fetch(target, {
    method: request.method, headers,
    body: mutation ? await request.arrayBuffer() : undefined,
    cache: "no-store", signal: AbortSignal.timeout(route.endsWith("/events") ? 1220000 : 30000),
  }).catch(() => null);
  if (!response) return NextResponse.json({ code: "SERVICE_UNAVAILABLE" }, { status: 503 });
  const outgoing = new Headers();
  for (const name of ["content-type", "cache-control", "x-accel-buffering", "last-modified", "etag"]) {
    const value = response.headers.get(name);
    if (value) outgoing.set(name, value);
  }
  return new Response(response.body, { status: response.status, headers: outgoing });
}

async function upstreamJson(route: string, method: string, token: string) {
  const response = await fetch(`${backend}${route}`, { method, headers: { authorization: `Bearer ${token}` },
    cache: "no-store", signal: AbortSignal.timeout(10000) }).catch(() => null);
  if (!response) return NextResponse.json({ code: "SERVICE_UNAVAILABLE" }, { status: 503 });
  return NextResponse.json(await response.json(), { status: response.status });
}

export const GET = proxy;
export const POST = proxy;
export const PATCH = proxy;
export const PUT = proxy;
export const DELETE = proxy;
