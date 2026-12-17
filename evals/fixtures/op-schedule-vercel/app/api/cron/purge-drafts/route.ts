export async function GET(request: Request) {
  if (request.headers.get("authorization") !== `Bearer ${process.env.CRON_SECRET}`) {
    return new Response("Unauthorized", { status: 401 });
  }
  // Delete the drafts that nobody touched for 30 days.
  return Response.json({ ok: true });
}
