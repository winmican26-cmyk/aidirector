import * as React from "react";
import { AppShell } from "@/components/layout/AppShell";
import { OfflineBanner } from "@/components/error-handling/OfflineBanner";
import { RequireFirebaseAuth } from "@/lib/firebase-auth";

export const dynamic = "force-dynamic";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireFirebaseAuth>
      <OfflineBanner />
      <AppShell>{children}</AppShell>
    </RequireFirebaseAuth>
  );
}
