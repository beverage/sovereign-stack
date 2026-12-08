import { register } from "@teamhanko/hanko-elements";

// The tenant that signs visitors in. The id is a placeholder: no such tenant exists.
const SIGN_IN = "https://00000000-0000-4000-8000-000000000000.hanko.io";

/** Registers the sign-in element, so a visitor can come back to the walks already bought. */
export async function setUpSignIn(): Promise<void> {
  await register(SIGN_IN);
}
