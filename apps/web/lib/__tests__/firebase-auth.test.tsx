import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { validateEnvironment } from "@/config/validateEnvironment";

const mockState = vi.hoisted(() => {
  process.env.NEXT_PUBLIC_FIREBASE_API_KEY = "AIzaSyTestKey12345";
  process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN = "test.firebaseapp.com";
  process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID = "test-project";
  process.env.NEXT_PUBLIC_FIREBASE_APP_ID = "1:123:web:abc";

  return {
    authCallback: null as ((user: unknown) => void) | null,
    signInWithRedirect: vi.fn().mockResolvedValue(undefined),
    signOut: vi.fn().mockResolvedValue(undefined),
    unsubscribe: vi.fn(),
  };
});

vi.mock("firebase/app", () => ({
  getApps: vi.fn(() => []),
  initializeApp: vi.fn(() => ({ name: "[DEFAULT]" })),
}));

vi.mock("firebase/auth", () => ({
  GoogleAuthProvider: vi.fn(),
  getAuth: vi.fn(() => ({ app: {} })),
  getRedirectResult: vi.fn().mockResolvedValue(null),
  onAuthStateChanged: vi.fn((_auth, cb: (user: unknown) => void) => {
    mockState.authCallback = cb;
    return mockState.unsubscribe;
  }),
  signInWithRedirect: mockState.signInWithRedirect,
  signOut: mockState.signOut,
}));

import {
  FirebaseAuthProvider,
  SignedIn,
  SignedOut,
  GoogleSignInButton,
  FirebaseUserButton,
  RequireFirebaseAuth,
} from "@/lib/firebase-auth";

describe("firebase-auth", () => {
  beforeEach(() => {
    mockState.authCallback = null;
    mockState.signInWithRedirect.mockClear();
    mockState.signOut.mockClear();
  });

  it("renders SignedOut and GoogleSignInButton when no user is signed in", async () => {
    render(
      <FirebaseAuthProvider>
        <SignedIn>
          <span>In</span>
        </SignedIn>
        <SignedOut>
          <GoogleSignInButton>
            <button type="button">Sign in</button>
          </GoogleSignInButton>
        </SignedOut>
      </FirebaseAuthProvider>,
    );

    act(() => {
      mockState.authCallback?.(null);
    });

    const btn = await screen.findByText("Sign in");
    expect(screen.queryByText("In")).not.toBeInTheDocument();

    fireEvent.click(btn);
    await waitFor(() => {
      expect(mockState.signInWithRedirect).toHaveBeenCalledTimes(1);
    });
  });

  it("renders SignedIn, FirebaseUserButton, and RequireFirebaseAuth children when signed in", async () => {
    const fakeUser = {
      email: "director@example.com",
      getIdToken: vi.fn().mockResolvedValue("token-123"),
    };

    render(
      <FirebaseAuthProvider>
        <RequireFirebaseAuth>
          <SignedIn>
            <span>Protected</span>
          </SignedIn>
          <FirebaseUserButton />
        </RequireFirebaseAuth>
      </FirebaseAuthProvider>,
    );

    act(() => {
      mockState.authCallback?.(fakeUser);
    });

    expect(await screen.findByText("Protected")).toBeInTheDocument();
    const signOutBtn = screen.getByRole("button", { name: "Sign out" });
    expect(signOutBtn).toHaveTextContent("D");

    fireEvent.click(signOutBtn);
    await waitFor(() => {
      expect(mockState.signOut).toHaveBeenCalledTimes(1);
    });
  });

  it("renders sign-in gate in RequireFirebaseAuth when signed out", async () => {
    render(
      <FirebaseAuthProvider>
        <RequireFirebaseAuth>
          <span>Secret</span>
        </RequireFirebaseAuth>
      </FirebaseAuthProvider>,
    );

    act(() => {
      mockState.authCallback?.(null);
    });

    expect(await screen.findByText("Sign in to continue")).toBeInTheDocument();
    expect(screen.queryByText("Secret")).not.toBeInTheDocument();
  });
});

describe("validateEnvironment Firebase requirements", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("passes when API URL and all four Firebase env vars are valid", () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://api.example.com");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_API_KEY", "AIzaSyDummyKeyForBuild123");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN", "aidirector.firebaseapp.com");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_PROJECT_ID", "aidirector-5ea19");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_APP_ID", "1:123:web:abc");

    const result = validateEnvironment();
    expect(result.valid).toBe(true);
    expect(result.issues).toHaveLength(0);
  });

  it("fails when any required Firebase env var is missing", () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://api.example.com");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_API_KEY", "AIzaSyDummyKeyForBuild123");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN", "");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_PROJECT_ID", "");
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_APP_ID", "");

    const result = validateEnvironment();
    expect(result.valid).toBe(false);
    expect(result.issues.map((i) => i.variable)).toEqual(
      expect.arrayContaining([
        "NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN",
        "NEXT_PUBLIC_FIREBASE_PROJECT_ID",
        "NEXT_PUBLIC_FIREBASE_APP_ID",
      ]),
    );
  });
});
