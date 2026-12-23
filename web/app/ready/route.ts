export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  const backend = process.env.GENIE_BACKEND_URL ?? "http://127.0.0.1:3001";
  try {
    const response = await fetch(`${backend}/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    if (!response.ok) {
      return Response.json({ status: "unavailable" }, { status: 503, headers: { "cache-control": "no-store" } });
    }
    return Response.json({ status: "ready" }, { headers: { "cache-control": "no-store" } });
  } catch {
    return Response.json({ status: "unavailable" }, { status: 503, headers: { "cache-control": "no-store" } });
  }
}
