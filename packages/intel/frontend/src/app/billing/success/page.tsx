'use client';

import { Suspense, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { CheckCircle2, Loader2 } from 'lucide-react';

function SuccessContent() {
  const searchParams = useSearchParams();
  const tier = searchParams.get('tier') || 'CREATOR';
  const isMock = searchParams.get('mock') === 'true';
  const [message, setMessage] = useState('Your transaction has been processed successfully.');

  useEffect(() => {
    async function syncSuccess() {
      const syncKey = `billing-sync-${tier}`;
      if (!isMock || sessionStorage.getItem(syncKey) === 'done') {
        return;
      }
      try {
        await fetch(`/api/billing/success?mock=true&tier=${encodeURIComponent(tier)}`);
        sessionStorage.setItem(syncKey, 'done');
        window.dispatchEvent(new Event('omegaclips-auth-changed'));
        setMessage('Your plan has been updated on the signed-in account.');
      } catch {
        setMessage('Checkout completed, but plan sync could not be confirmed yet.');
      }
    }
    void syncSuccess();
  }, [isMock, tier]);

  return (
    <div className="flex min-h-[80vh] flex-col items-center justify-center p-4 text-center">
      <div className="glass-card max-w-md p-8 space-y-6 animate-in zoom-in-95 duration-500">
        <div className="mx-auto w-20 h-20 rounded-full bg-emerald-500/20 flex items-center justify-center text-emerald-400">
          <CheckCircle2 className="w-10 h-10" />
        </div>
        
        <div className="space-y-2">
          <h1 className="text-3xl font-bold text-white">Payment Successful!</h1>
          <p className="text-[#a0a0b8]">{message}</p>
        </div>

        <div className="bg-[#07111f]/60 rounded-2xl p-4 border border-[#ffffff]/[0.06]">
          <div className="text-xs font-bold uppercase tracking-widest text-[#5a5a72] mb-1">Plan Activated</div>
          <div className="text-xl font-bold text-sky-300">{tier}</div>
          <p className="text-sm text-[#7b93ad] mt-2">
            Your credits have been added to your account. You can now generate high-impact highlights and export more clips.
          </p>
        </div>

        <Link href="/" className="btn btn--primary w-full">
          Return to Dashboard
        </Link>
      </div>
    </div>
  );
}

export default function BillingSuccessPage() {
  return (
    <Suspense fallback={
      <div className="flex h-screen items-center justify-center">
        <Loader2 className="h-10 w-10 animate-spin text-sky-400" />
      </div>
    }>
      <SuccessContent />
    </Suspense>
  );
}
