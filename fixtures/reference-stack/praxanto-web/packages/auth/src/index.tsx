// The one place that knows how Praxanto signs people in. Apps import this package, never the provider.
import { ClerkProvider, RedirectToSignIn, SignedIn, SignedOut, useAuth } from "@clerk/clerk-react";
import type { ComponentType } from "react";

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;

/** Wraps a page so it only renders for a signed-in patient or staff member. */
export function withAuth<P extends object>(Page: ComponentType<P>) {
  return function Guarded(props: P) {
    return (
      <ClerkProvider publishableKey={publishableKey}>
        <SignedIn>
          <Page {...props} />
        </SignedIn>
        <SignedOut>
          <RedirectToSignIn />
        </SignedOut>
      </ClerkProvider>
    );
  };
}

/** The session token the API expects in the Authorization header. */
export function useSessionToken(): () => Promise<string | null> {
  const { getToken } = useAuth();
  return () => getToken();
}
