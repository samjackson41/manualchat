"use client";

// Firebase Auth bridge. These NEXT_PUBLIC_FIREBASE_* values are inlined at build
// time by the static export; they are the Firebase *web app config*, which is
// public by design (the apiKey is a project identifier that scopes browser calls
// to the project — access is enforced by Firebase Auth + the backend allowlist,
// not by that key). Keys are supplied at deploy time, never committed here.

import { initializeApp, getApps, type FirebaseApp } from "firebase/app";
import {
  getAuth,
  GoogleAuthProvider,
  onIdTokenChanged,
  signInWithEmailAndPassword,
  signInWithPopup,
  type User,
} from "firebase/auth";

function firebaseConfig() {
  return {
    apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY,
    authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,
    projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID,
    appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID,
  };
}

export function firebaseReady(): boolean {
  const cfg = firebaseConfig();
  return Boolean(cfg.apiKey && cfg.projectId && cfg.appId);
}

let app: FirebaseApp | null = null;

function getApp(): FirebaseApp {
  if (app) return app;
  if (!firebaseReady()) {
    throw new Error(
      "Firebase is not configured (missing NEXT_PUBLIC_FIREBASE_* at build time)",
    );
  }
  app = getApps().length ? getApps()[0] : initializeApp(firebaseConfig());
  return app;
}

/** The Firebase auth client, or null when Firebase isn't configured. */
export function firebaseAuth() {
  return getAuth(getApp());
}

export async function signInWithGoogle(): Promise<void> {
  await signInWithPopup(firebaseAuth(), new GoogleAuthProvider());
}

export async function signInWithEmailPassword(
  email: string,
  password: string,
): Promise<void> {
  await signInWithEmailAndPassword(firebaseAuth(), email, password);
}

export function signOut(): Promise<void> {
  return firebaseAuth().signOut();
}

/**
 * Subscribe to the Firebase ID token. Fires immediately with the current state
 * and again whenever the token refreshes, so `authFetch` always holds a live
 * token. Returns an unsubscribe function.
 */
export function onUserToken(
  cb: (token: string | null, user: User | null) => void,
): () => void {
  return onIdTokenChanged(firebaseAuth(), async (user) => {
    if (user) cb(await user.getIdToken(), user);
    else cb(null, null);
  });
}
