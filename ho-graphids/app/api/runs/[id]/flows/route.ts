import { exportFlows, getConnections, getFlow, queryFlows } from "@/lib/graphids/flows";

type Ctx = { params: Promise<{ id: string }> };

const notFound = () => Response.json({ error: "No session data for this run" }, { status: 404 });

// ?flow=<id> one session, ?graph=<ip> that host's connections, ?format=csv export, otherwise a filtered page of sessions.
export async function GET(req: Request, ctx: Ctx) {
  const q = new URL(req.url).searchParams;
  const { id } = await ctx.params;

  if (q.has("flow")) {
    const detail = getFlow(id, Number(q.get("flow")) || 0);
    return detail ? Response.json(detail) : notFound();
  }
  if (q.has("graph")) {
    const connections = getConnections(id, q.get("graph")!);
    return connections ? Response.json(connections) : notFound();
  }
  if (q.get("format") === "csv") {
    const csv = exportFlows(id, q);
    if (csv === null) return notFound();
    return new Response(csv, {
      headers: {
        "content-type": "text/csv; charset=utf-8",
        "content-disposition": `attachment; filename="${id}-sessions.csv"`,
      },
    });
  }
  const page = queryFlows(id, q);
  return page ? Response.json(page) : notFound();
}
