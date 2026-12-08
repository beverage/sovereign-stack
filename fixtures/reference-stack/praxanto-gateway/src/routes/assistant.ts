import { Hono } from "hono";
import { requireSession } from "../auth";
import { assistant as askAssistant } from "../upstreams/assistant";

export const assistant = new Hono();

assistant.use("*", requireSession);

assistant.post("/", async (c) => {
  const { description } = await c.req.json();
  return askAssistant(String(description ?? ""));
});
