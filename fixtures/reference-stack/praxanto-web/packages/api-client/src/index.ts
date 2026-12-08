// Every app reaches the Praxanto API through this client.
const GATEWAY = "https://praxanto-gateway.fly.dev";

export interface Slot {
  id: string;
  practitioner: string;
  startsAt: string;
}

export interface Appointment {
  id: string;
  slot: Slot;
  status: "booked" | "cancelled";
  invoiceUrl: string | null;
}

export async function api<T>(path: string, token: string | null, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${GATEWAY}${path}`, {
    ...init,
    headers: { "content-type": "application/json", authorization: `Bearer ${token ?? ""}` },
  });
  if (!response.ok) {
    throw new Error(`Praxanto API answered ${response.status}`);
  }
  return (await response.json()) as T;
}
