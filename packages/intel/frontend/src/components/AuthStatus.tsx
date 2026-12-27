'use client';

import React from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

type SessionUser = {
  user_id: string;
  email: string;
  display_name?: string | null;
  plan: string;
  credits_remaining: number;
};

import { useAuth } from '@/lib/AuthContext';

export default function AuthStatus() {
  const router = useRouter();
  const { user, loading, refresh } = useAuth();

  async function handleLogout() {
    await fetch('/api/auth/logout', { method: 'POST' });
    window.dispatchEvent(new Event('omegaclips-auth-changed'));
    await refresh();
    router.push('/login');
    router.refresh();
  }

  if (loading) {
    return <div className="text-xs text-slate-400">Session...</div>;
  }

  if (!user) {
    return (
      <div className="flex items-center gap-2">
        <Link href="/login" className="btn--ghost btn text-xs">
          Login
        </Link>
        <Link href="/signup" className="btn--ghost btn text-xs">
          Sign Up
        </Link>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <div className="rounded-2xl border border-white/10 bg-white/5 px-3 py-2 text-right">
        <div className="text-[10px] uppercase tracking-[0.2em] text-slate-400">{user.plan} plan</div>
        <div className="text-xs text-white">{user.display_name || user.email}</div>
        <div className="text-[11px] text-sky-300">{user.credits_remaining} credits</div>
      </div>
      <Link href="/billing" className="btn--ghost btn text-xs">
        Billing
      </Link>
      <button onClick={() => void handleLogout()} className="btn--ghost btn text-xs">
        Logout
      </button>
    </div>
  );
}
