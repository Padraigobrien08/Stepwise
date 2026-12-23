import { clientIp, proxyJson } from "@/lib/backend";

export const dynamic = "force-dynamic";

/** Questions this visitor has left in the public demo; 404 when it isn't one. */
export async function GET(request: Request) {
  const ip = clientIp(request);
  return proxyJson("/demo/status", { headers: ip ? { "X-Client-IP": ip } : undefined });
}
