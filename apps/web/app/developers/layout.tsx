import * as React from "react";
import { AppShell } from "@/components/layout/AppShell";
import { OfflineBanner } from "@/components/error-handling/OfflineBanner";
import { RequireFirebaseAuth } from "@/lib/firebase-auth";

/**
 * Developer portal shell. Sibling to /app/* rather than nested under it
 * (API keys are a tenant-level concern, not scoped to a particular
 * pipeline screen) but reuses the same authenticated AppShell so it reads
 * as part of the dashboard, not an orphan page — see Sidebar's
 * NAV_BOTTOM entry.
 *
 * Dynamic for the same reason as /app: it reads live tenant state and
 * uses the auth account button, which can't be statically prerendered.
 */
export const dynamic = "force-dynamic";

export default function DevelopersLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireFirebaseAuth>
      <OfflineBanner />
      <AppShell>{children}</AppShell>
    </RequireFirebaseAuth>
  );
}
