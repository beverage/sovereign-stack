// The one place that knows where the Flanova API is served.
const API = "https://flanovaprod-api.functions.fnc.fr-par.scw.cloud";

export interface Walk {
  id: string;
  town: string;
  title: string;
  minutes: number;
  audioUrl: string | null;
}

export async function get<T>(path: string): Promise<T> {
  const response = await fetch(`${API}${path}`);
  if (!response.ok) {
    throw new Error(`Flanova API answered ${response.status}`);
  }
  return (await response.json()) as T;
}

export async function post<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new Error(`Flanova API answered ${response.status}`);
  }
  return (await response.json()) as T;
}
