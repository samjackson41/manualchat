"use client";

// The single authentication entry point. Firebase Auth mints a Google ID token;
// this component hands it to `authFetch` (attached on every request) and shows a
// sign-in screen when there is no user, or a "not allowed" screen when the
// backend 401/403s the current account (DECISIONS R12 alternative).

import { useEffect, useState, type ReactNode } from "react";
import type { User } from "firebase/auth";
import {
  setAuthErrorHandler,
  setAuthToken,
  setTokenRefresher,
} from "@/lib/api";
import {
  firebaseAuth,
  firebaseReady,
  onUserToken,
  signInWithEmailPassword,
  signInWithGoogle,
} from "@/lib/firebase";

type GateState = "loading" | "signed-out" | "signed-in" | "denied";

export function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<GateState>("loading");
  const [email, setEmail] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [emailInput, setEmailInput] = useState<string>("");
  const [passwordInput, setPasswordInput] = useState<string>("");

  useEffect(() => {
    // Without Firebase config (e.g. local dev against an open backend), fall
    // straight through so the UI still renders.
    if (!firebaseReady()) {
      setState("signed-in");
      return;
    }

    const unsubscribe = onUserToken((token, user: User | null) => {
      setAuthToken(token);
      setEmail(user?.email ?? null);
      setState(user ? "signed-in" : "signed-out");
    });

    // Mint a token per request: the callback above only fires on refresh
    // boundaries, so a long-lived tab would otherwise keep sending a token that
    // has quietly expired and every API call would 401.
    setTokenRefresher(async () => {
      const user = firebaseAuth().currentUser;
      return user ? user.getIdToken() : null;
    });

    setAuthErrorHandler((status) => {
      if (status === 401 || status === 403) setState("denied");
    });

    return () => {
      unsubscribe();
      setAuthErrorHandler(null);
      setTokenRefresher(null);
      setAuthToken(null);
    };
  }, []);

  const signInGoogle = async () => {
    setError(null);
    try {
      await signInWithGoogle();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    }
  };

  const signInEmail = async () => {
    setError(null);
    try {
      await signInWithEmailPassword(emailInput.trim(), passwordInput);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    }
  };

  if (state === "loading") {
    return (
      <main className="flex h-dvh items-center justify-center p-6">
        <p className="text-muted-foreground text-sm">Loading…</p>
      </main>
    );
  }

  if (state === "signed-out" || state === "denied") {
    return (
      <main className="flex h-dvh items-center justify-center p-6">
        <div className="max-w-md rounded-lg border p-6 text-center">
          <h1 className="text-lg font-semibold">ManualChat</h1>
          <p className="text-muted-foreground mt-2 text-sm">
            {state === "denied"
              ? "This account is not allowed on this app, or the session has expired. Sign in with an allowed account to continue."
              : "Sign in to continue."}
          </p>
          {email && (
            <p className="text-muted-foreground mt-1 text-xs">
              Signed in as {email}
            </p>
          )}
          {error && (
            <p className="text-destructive mt-2 text-sm">{error}</p>
          )}
          <button
            type="button"
            className="mt-4 w-full rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground"
            onClick={signInGoogle}
          >
            Sign in with Google
          </button>
          <div className="my-4 flex items-center gap-2 text-xs text-muted-foreground">
            <span className="h-px flex-1 bg-border" />
            or
            <span className="h-px flex-1 bg-border" />
          </div>
          <form
            className="flex flex-col gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void signInEmail();
            }}
          >
            <input
              type="email"
              aria-label="Email"
              placeholder="Email"
              value={emailInput}
              onChange={(e) => setEmailInput(e.target.value)}
              className="rounded-md border bg-background px-3 py-2 text-sm"
            />
            <input
              type="password"
              aria-label="Password"
              placeholder="Password"
              value={passwordInput}
              onChange={(e) => setPasswordInput(e.target.value)}
              className="rounded-md border bg-background px-3 py-2 text-sm"
            />
            <button
              type="submit"
              className="w-full rounded-md border px-4 py-2 text-sm font-medium"
            >
              Sign in with Email
            </button>
          </form>
        </div>
      </main>
    );
  }

  return <>{children}</>;
}
