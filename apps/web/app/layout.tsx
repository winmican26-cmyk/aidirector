import type { Metadata } from "next";
import { FirebaseAuthProvider } from "@/lib/firebase-auth";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Director — Sports-tech AI for short-form video",
  description:
    "Autonomous AI Director for short-form sports video. Cinematic editing at compute speed.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <FirebaseAuthProvider>
          {children}
          {/* Global overlay components — always mounted */}
          <Sprint45Overlays />
        </FirebaseAuthProvider>
      </body>
    </html>
  );
}

/**
 * Sprint 4.5 global overlay components.
 * Rendered outside the page tree so they stack above everything.
 */
import { Toaster } from "@/components/ui/Toaster";
import { RateLimitListener } from "@/components/error-handling/RateLimitListener";
import { BillingLimitListener } from "@/components/error-handling/BillingLimitListener";

function Sprint45Overlays() {
  return (
    <>
      <RateLimitListener />
      <BillingLimitListener />
      <Toaster />
    </>
  );
}
