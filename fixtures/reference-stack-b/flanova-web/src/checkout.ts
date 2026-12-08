import { post } from "./api";

/** Asks the API for a payment page for one walk and sends the visitor there. */
export async function buy(walkId: string, email: string): Promise<void> {
  const { checkoutUrl } = await post<{ checkoutUrl: string }>("/purchases", { walkId, email });
  window.location.assign(checkoutUrl);
}
