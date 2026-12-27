'use client';

import { FormEvent, useState, useEffect } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense } from 'react';

function ForgotPasswordForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [step, setStep] = useState<'request' | 'reset'>('request');
  const [token, setToken] = useState('');

  // If a token is provided in the URL (from email link), go straight to reset step
  useEffect(() => {
    const urlToken = searchParams.get('token');
    if (urlToken) {
      setToken(urlToken);
      setStep('reset');
      // Try to extract email from token (it's in the format email:expires:signature)
      const parts = urlToken.split(':');
      if (parts.length >= 1) {
        setEmail(parts[0]);
      }
    }
  }, [searchParams]);

  async function handleRequestReset(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await fetch('/api/auth/request-password-reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data?.detail || 'Request failed');
      }
      // Dev mode: token is returned directly
      if (data.token) {
        setToken(data.token);
        setStep('reset');
        setSuccess('Token generated. Enter your new password below.');
      } else {
        setSuccess(data.message || 'If an account exists, a reset link has been sent to your email.');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleResetPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await fetch('/api/auth/reset-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email,
          password: newPassword,
          token: token,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data?.detail || 'Reset failed');
      }
      setSuccess('Password reset successfully! Redirecting to login...');
      setTimeout(() => {
        router.push('/login');
      }, 2000);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Reset failed');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-md">
      <div className="glass-card p-8">
        <div className="text-[11px] uppercase tracking-[0.2em] text-slate-400">Recovery</div>
        <h1 className="mt-2 text-3xl font-semibold text-white">Reset Password</h1>
        <p className="mt-2 text-sm text-slate-300">
          {step === 'request'
            ? 'Enter your email to receive a password reset link.'
            : 'Enter your new password to complete the reset.'}
        </p>

        {step === 'request' ? (
          <form onSubmit={handleRequestReset} className="mt-6 space-y-4">
            <div>
              <label className="text-[10px] uppercase text-slate-500 font-bold ml-1 mb-1 block">Account Email</label>
              <input
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="email@example.com"
                className="input w-full"
                required
              />
            </div>

            {error ? (
              <div className="rounded-xl border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-100 whitespace-pre-wrap">
                {error}
              </div>
            ) : null}

            {success ? (
              <div className="rounded-xl border border-emerald-400/20 bg-emerald-400/10 px-4 py-3 text-sm text-emerald-100">
                {success}
              </div>
            ) : null}

            <button type="submit" disabled={loading} className="btn--primary btn w-full justify-center">
              {loading ? 'Sending...' : 'Send Reset Link'}
            </button>
          </form>
        ) : (
          <form onSubmit={handleResetPassword} className="mt-6 space-y-4">
            <div>
              <label className="text-[10px] uppercase text-slate-500 font-bold ml-1 mb-1 block">Account Email</label>
              <input
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="email@example.com"
                className="input w-full"
                required
              />
            </div>

            <div>
              <label className="text-[10px] uppercase text-slate-500 font-bold ml-1 mb-1 block">New Password</label>
              <input
                type="password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                placeholder="New password (min 8 chars)"
                className="input w-full"
                required
                minLength={8}
              />
            </div>

            {error ? (
              <div className="rounded-xl border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-100 whitespace-pre-wrap">
                {error}
              </div>
            ) : null}

            {success ? (
              <div className="rounded-xl border border-emerald-400/20 bg-emerald-400/10 px-4 py-3 text-sm text-emerald-100">
                {success}
              </div>
            ) : null}

            <button type="submit" disabled={loading} className="btn--primary btn w-full justify-center">
              {loading ? 'Processing...' : 'Reset Password'}
            </button>
          </form>
        )}

        <p className="mt-5 text-sm text-slate-400 text-center">
          Back to <Link href="/login" className="text-sky-300 hover:text-sky-200">Login</Link>
        </p>
      </div>
    </div>
  );
}

export default function ForgotPasswordPage() {
  return (
    <Suspense fallback={<div className="flex h-screen items-center justify-center text-slate-400">Loading...</div>}>
      <ForgotPasswordForm />
    </Suspense>
  );
}
