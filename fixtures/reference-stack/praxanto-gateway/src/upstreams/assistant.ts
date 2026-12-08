const ASSISTANT = process.env.PRAXANTO_ASSISTANT_URL;

/** Asks the assistant service which kind of appointment fits a patient's description. */
export function assistant(description: string): Promise<Response> {
  return fetch(`${ASSISTANT}/triage`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ description }),
  });
}
