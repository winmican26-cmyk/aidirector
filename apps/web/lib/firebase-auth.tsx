"use client";

import React, {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { useRouter } from "next/navigation";
import { getApps, initializeApp, type FirebaseApp } from "firebase/app";
import {
  GoogleAuthProvider,
  getAuth,
  onAuthStateChanged,
  getRedirectResult,
  signInWithRedirect,
  signOut,
  type Auth,
  type User,
} from "firebase/auth";

const config = {
  apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY,
  authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,
  projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID,
  appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID,
};

const app: FirebaseApp | null =
  config.apiKey && config.projectId
    ? (getApps()[0] ?? initializeApp(config))
    : null;

const auth: Auth | null = app ? getAuth(app) : null;

export interface FirebaseAuthContextValue {
  user: User | null;
  loading: boolean;
  authError: string | null;
  getToken: () => Promise<string | null>;
  signIn: () => Promise<void>;
  signOutUser: () => Promise<void>;
}

const Context = createContext<FirebaseAuthContextValue>({
  user: null,
  loading: true,
  authError: null,
  getToken: async () => null,
  signIn: async () => {},
  signOutUser: async () => {},
});

/**
 * Provides Firebase Authentication state and Google Sign-In actions to client components.
 */
export function FirebaseAuthProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const router = useRouter();

  useEffect(() => {
    if (!auth) {
      setLoading(false);
      return;
    }
    // Redirect sign-in is primary. The auth handler must be served from
    // this app's own domain (next.config rewrites /__/auth/* to the
    // project's firebaseapp.com handler, and
    // NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN is this app's hostname): with a
    // cross-domain authDomain, Chrome storage partitioning drops the
    // redirect result and the app returns still signed out with no
    // error (verified in prod for both popup and redirect).
    getRedirectResult(auth)
      .then((result) => {
        console.info(
          "[auth] getRedirectResult:",
          result?.user ? `signed in as ${result.user.email}` : "no result",
        );
        if (!result?.user && sessionStorage.getItem("aidirector-signin-redirect")) {
          setAuthError(
            "Sign-in returned without a session. Check that this domain is in Firebase Authentication → Settings → Authorized domains and that NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN matches this site's hostname, then try again.",
          );
        }
      })
      .catch((err) => {
        const code = (err as { code?: string })?.code ?? "";
        console.warn("[auth] getRedirectResult error:", code || err);
        setAuthError(
          code === "auth/unauthorized-domain"
            ? "Sign-in is not enabled for this domain yet. Add this site under Firebase Authentication → Settings → Authorized domains, then try again."
            : `Sign-in failed${code ? ` (${code})` : ""}. Please try again.`,
        );
      });
    return onAuthStateChanged(
      auth,
      (nextUser: User | null) => {
        setUser(nextUser);
        setLoading(false);
        if (nextUser) setAuthError(null);
        if (nextUser && sessionStorage.getItem("aidirector-signin-redirect")) {
          sessionStorage.removeItem("aidirector-signin-redirect");
          router.push("/app");
        }
      },
      () => setLoading(false),
    );
  }, [router]);

  const value = useMemo<FirebaseAuthContextValue>(
    () => ({
      user,
      loading,
      authError,
      getToken: async () => (user ? user.getIdToken() : null),
      signIn: async () => {
        if (!auth) {
          throw new Error("Firebase web configuration is missing");
        }
        sessionStorage.setItem("aidirector-signin-redirect", "1");
        await signInWithRedirect(auth, new GoogleAuthProvider());
      },
      signOutUser: async () => {
        if (auth) {
          await signOut(auth);
        }
      },
    }),
    [user, loading, authError],
  );

  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export const useFirebaseAuth = (): FirebaseAuthContextValue =>
  useContext(Context);

/**
 * Renders children only once auth has resolved and a user is signed in.
 */
export function SignedIn({ children }: { children: React.ReactNode }) {
  const { user, loading } = useFirebaseAuth();
  return !loading && user ? <>{children}</> : null;
}

/**
 * Renders children only once auth has resolved and no user is signed in.
 */
export function SignedOut({ children }: { children: React.ReactNode }) {
  const { user, loading } = useFirebaseAuth();
  return !loading && !user ? <>{children}</> : null;
}

/**
 * Wraps trigger UI to launch Firebase Google Sign-In on click or keyboard activation.
 */
export function GoogleSignInButton({
  children,
}: {
  children: React.ReactNode;
}) {
  const { signIn, authError } = useFirebaseAuth();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSignIn = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await signIn(); // navigates to Google; returns via getRedirectResult
    } catch (err) {
      const code = (err as { code?: string })?.code ?? "";
      const message =
        code === "auth/unauthorized-domain"
          ? "Sign-in is not enabled for this domain yet. Add this site under Firebase Authentication → Settings → Authorized domains, then try again."
          : `Sign-in failed${code ? ` (${code})` : ""}. Please try again.`;
      setError(message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className="inline-flex flex-col items-start gap-2">
      <span
        onClick={() => void handleSignIn()}
        role="button"
        tabIndex={0}
        aria-disabled={busy}
        className="inline-block cursor-pointer"
        onKeyDown={(e: React.KeyboardEvent<HTMLSpanElement>) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            void handleSignIn();
          }
        }}
      >
        {children}
      </span>
      {error ?? authError ? (
        <span role="alert" className="max-w-xs text-xs text-red-400">
          {error ?? authError}
        </span>
      ) : null}
    </span>
  );
}

/**
 * Displays the signed-in user's initial avatar and signs out on click.
 */
export function FirebaseUserButton() {
  const { user, signOutUser } = useFirebaseAuth();
  if (!user) return null;

  return (
    <button
      type="button"
      onClick={() => void signOutUser()}
      aria-label="Sign out"
      title={user.email ?? "Sign out"}
      className="h-9 w-9 rounded-full bg-emerald-500 text-black font-bold"
    >
      {user.email?.[0]?.toUpperCase() ?? "U"}
    </button>
  );
}

/**
 * Protects authenticated route layouts, showing a sign-in screen to unauthenticated visitors.
 */
export function RequireFirebaseAuth({
  children,
}: {
  children: React.ReactNode;
}) {
  const { user, loading } = useFirebaseAuth();

  if (loading) {
    return <div className="min-h-screen" aria-busy="true" />;
  }

  if (!user) {
    return (
      <main className="min-h-screen grid place-items-center">
        <section className="space-y-4 text-center">
          <h1 className="text-xl font-semibold">Sign in to continue</h1>
          <GoogleSignInButton>
            <button
              type="button"
              className="rounded-lg bg-emerald-400 px-5 py-3 font-semibold text-black"
            >
              Continue with Google
            </button>
          </GoogleSignInButton>
        </section>
      </main>
    );
  }

  return <>{children}</>;
}
