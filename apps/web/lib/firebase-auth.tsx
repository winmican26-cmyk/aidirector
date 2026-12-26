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
  signInWithPopup,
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
  getToken: () => Promise<string | null>;
  signIn: () => Promise<void>;
  signOutUser: () => Promise<void>;
}

const Context = createContext<FirebaseAuthContextValue>({
  user: null,
  loading: true,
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

  useEffect(() => {
    if (!auth) {
      setLoading(false);
      return;
    }
    return onAuthStateChanged(auth, (nextUser: User | null) => {
      setUser(nextUser);
      setLoading(false);
    });
  }, []);

  const value = useMemo<FirebaseAuthContextValue>(
    () => ({
      user,
      loading,
      getToken: async () => (user ? user.getIdToken() : null),
      signIn: async () => {
        if (!auth) {
          throw new Error("Firebase web configuration is missing");
        }
        await signInWithPopup(auth, new GoogleAuthProvider());
      },
      signOutUser: async () => {
        if (auth) {
          await signOut(auth);
        }
      },
    }),
    [user, loading],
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
  const { signIn } = useFirebaseAuth();
  return (
    <span
      onClick={() => void signIn()}
      role="button"
      tabIndex={0}
      onKeyDown={(e: React.KeyboardEvent<HTMLSpanElement>) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          void signIn();
        }
      }}
    >
      {children}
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
 * Protects authenticated route layouts, redirecting unauthenticated visitors to "/".
 */
export function RequireFirebaseAuth({
  children,
}: {
  children: React.ReactNode;
}) {
  const { user, loading } = useFirebaseAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) {
      router.replace("/");
    }
  }, [loading, user, router]);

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
