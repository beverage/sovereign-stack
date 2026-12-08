import { Hono } from "hono";
import { requireSession } from "../auth";
import { booking } from "../upstreams/booking";

export const appointments = new Hono();

appointments.use("*", requireSession);

appointments.get("/slots", (c) => booking("/slots", c.get("userId")));
appointments.get("/mine", (c) => booking("/appointments?mine=1", c.get("userId")));
appointments.get("/today", (c) => booking("/appointments?today=1", c.get("userId")));

appointments.post("/", async (c) => {
  const body = await c.req.text();
  return booking("/appointments", c.get("userId"), { method: "POST", body });
});
