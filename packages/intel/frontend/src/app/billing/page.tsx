'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

type SessionUser = {
  user_id: string;
  email: string;
  display_name?: string | null;
  plan: string;
  credits_remaining: number;
};

const TIERS = [
  { tier: 'FREE', price: 'EUR0', description: 'Preview and test the engine.', cta: 'Current baseline' },
  { tier: 'CREATOR', price: 'EUR12', description: 'Unlock export and long-form generation.', cta: 'Upgrade to Creator' },
  { tier: 'PRO', price: 'EUR29', description: 'Higher limits for real production usage.', cta: 'Upgrade to Pro' },
];

export default function BillingPage() {
  const router = useRouter();
  const [user, setUser] = useState<SessionUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyTier, setBusyTier] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadSession() {
      try {
        const res = await fetch('/api/auth/session', { cache: 'no-store' });
        if (!res.ok) {
          router.push('/login');
          return;
        }
        const data = await res.json();
        setUser(data.user || null);
      } finally {
        setLoading(false);
      }
    }
    void loadSession();
  }, [router]);

  async function upgrade(tier: string) {
    setBusyTier(tier);
    setError(null);
    try {
      const res = await fetch('/api/billing/checkout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tier }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data?.detail === 'string' ? data.detail : 'Checkout failed');
      }
      if (typeof data?.url === 'string') {
        window.location.href = data.url;
        return;
      }
      throw new Error('Checkout URL missing');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Checkout failed');
    } finally {
      setBusyTier(null);
    }
  }

  if (loading) {
    return <div className="text-sm text-slate-400">Loading billing...</div>;
  }

  if (!user) {
    return null;
  }

  return (
    <div className="space-y-8">
      <div>
        <div className="text-[11px] uppercase tracking-[0.2em] text-slate-400">Billing</div>
        <h1 className="mt-2 text-3xl font-semibold text-white">Plan and credits</h1>
        <p className="mt-2 text-sm text-slate-300">
          Signed in as {user.display_name || user.email}. Your current plan is {user.plan} with {user.credits_remaining} credits remaining.
        </p>
      </div>
      {error ? <div className="rounded-xl border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-100">{error}</div> : null}
      <div className="grid gap-5 md:grid-cols-3">
        {TIERS.map((item) => (
          <div key={item.tier} className={`glass-card p-6 ${user.plan === item.tier ? 'border-sky-400/30' : ''}`}>
            <div className="text-[11px] uppercase tracking-[0.2em] text-slate-400">{item.tier}</div>
            <div className="mt-2 text-3xl font-semibold text-white">{item.price}</div>
            <p className="mt-3 text-sm text-slate-300">{item.description}</p>
            <button
              onClick={() => void upgrade(item.tier)}
              disabled={item.tier === 'FREE' || busyTier === item.tier}
              className="btn--primary btn mt-6 w-full justify-center disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busyTier === item.tier ? 'Redirecting...' : item.tier === user.plan ? 'Current plan' : item.cta}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
