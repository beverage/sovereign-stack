import { verifyToken } from "@clerk/backend";
import type { Context, Next } from "hono";

/** Rejects a request with no valid session, and passes the caller's id on. */
export async function requireSession(c: Context, next: Next) {
  const token = (c.req.header("authorization") ?? "").replace(/^Bearer /, "");
  try {
    const session = await verifyToken(token, { secretKey: process.env.CLERK_SECRET_KEY });
    c.set("userId", session.sub);
  } catch {
    return c.json({ error: "not signed in" }, 401);
  }
  await next();
}
