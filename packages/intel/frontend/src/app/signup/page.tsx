'use client';

import { FormEvent, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

export default function SignupPage() {
  const router = useRouter();
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('/api/auth/signup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ display_name: displayName, email, password }),
      });
      if (!res.ok) {
        let errorMessage = 'Signup failed';
        try {
          const data = await res.json();
          errorMessage = typeof data?.detail === 'string' ? data.detail : errorMessage;
          if (data?.traceback) {
            errorMessage += `\n\nTechnical details:\n${data.traceback}`;
          }
        } catch {
          errorMessage = `Server error (${res.status})`;
        }
        throw new Error(errorMessage);
      }
      const data = await res.json();
      window.dispatchEvent(new Event('omegaclips-auth-changed'));
      router.push('/billing');
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Signup failed');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-md">
      <div className="glass-card p-8">
        <div className="text-[11px] uppercase tracking-[0.2em] text-slate-400">Sign Up</div>
        <h1 className="mt-2 text-3xl font-semibold text-white">Create your account</h1>
        <p className="mt-2 text-sm text-slate-300">Start with a persistent identity, free credits, and a real upgrade path.</p>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <input
            type="text"
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
            placeholder="Name"
            className="input w-full"
          />
          <input
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="Email"
            className="input w-full"
            required
          />
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Password (min 8 characters)"
            className="input w-full"
            required
            minLength={8}
          />
          {error ? <div className="rounded-xl border border-red-400/20 bg-red-400/10 px-4 py-3 text-sm text-red-100 whitespace-pre-wrap">{error}</div> : null}
          <button type="submit" disabled={loading} className="btn--primary btn w-full justify-center">
            {loading ? 'Creating account...' : 'Create account'}
          </button>
        </form>

        <p className="mt-5 text-sm text-slate-400">
          Already have an account? <Link href="/login" className="text-sky-300 hover:text-sky-200">Login</Link>
        </p>
      </div>
    </div>
  );
}
