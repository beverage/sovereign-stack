import { Hono } from "hono";
import { appointments } from "./routes/appointments";
import { assistant } from "./routes/assistant";

const app = new Hono();

app.get("/health", (c) => c.json({ ok: true }));
app.route("/appointments", appointments);
app.route("/assistant", assistant);

export default { port: 8080, fetch: app.fetch };
