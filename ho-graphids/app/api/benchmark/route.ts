import { readBenchmark } from "@/lib/graphids/benchmark";

export async function GET(req: Request) {
  new URL(req.url); // reading the request keeps this route dynamic
  return Response.json(readBenchmark());
}
