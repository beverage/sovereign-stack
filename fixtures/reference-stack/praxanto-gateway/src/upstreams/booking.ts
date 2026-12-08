const BOOKING = process.env.PRAXANTO_BOOKING_URL;

/** Passes a request on to the booking service, on behalf of a signed-in user. */
export function booking(path: string, userId: string, init: RequestInit = {}): Promise<Response> {
  return fetch(`${BOOKING}${path}`, {
    ...init,
    headers: { "content-type": "application/json", "x-praxanto-user": userId },
  });
}
