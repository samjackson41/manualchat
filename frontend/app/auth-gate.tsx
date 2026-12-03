"use client";

// Turns an unauthenticated browser into a clear "sign in again" screen instead
// of a silently empty UI. Every API call fans its 401/403 into `authFetch`,
// which invokes this handler; the app is gated by IAP (DECISIONS R12).

import { useEffect, useState, type ReactNode } from "react";
import { setAuthErrorHandler } from "@/lib/api";

export function AuthGate({ children }: { children: ReactNode }) {
  const [denied, setDenied] = useState(false);

  useEffect(() => {
    setAuthErrorHandler((status) => {
      if (status === 401 || status === 403) setDenied(true);
    });
    return () => setAuthErrorHandler(null);
  }, []);

  if (denied) {
    return (
      <main className="flex h-dvh items-center justify-center p-6">
        <div className="max-w-md rounded-lg border p-6 text-center">
          <h1 className="text-lg font-semibold">Signed out</h1>
          <p className="text-muted-foreground mt-2 text-sm">
            Your session has expired or you are not allowed here. Sign in again
            to continue, or contact the owner if you should have access.
          </p>
          <button
            type="button"
            className="mt-4 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground"
            onClick={() => window.location.reload()}
          >
            Sign in again
          </button>
        </div>
      </main>
    );
  }

  return <>{children}</>;
}
