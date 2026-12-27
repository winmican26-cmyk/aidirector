'use client';

import Link from 'next/link';
import Image from 'next/image';
import { useAuth } from '@/lib/AuthContext';
import AuthStatus from '@/components/AuthStatus';
import logo from './logo.png';

export default function Navbar() {
  const { user, loading } = useAuth();

  return (
    <header className="sticky top-0 z-50 border-b border-white/10 bg-[#020408]/72 backdrop-blur-xl">
      <div className="mx-auto flex h-[72px] max-w-7xl items-center justify-between px-6">
        <div className="flex items-center gap-4">
          <Link href="/" className="flex items-center gap-3 transition-transform duration-200 hover:scale-[1.01]">
            <div className="overflow-hidden rounded-2xl border border-sky-200/20 bg-white/5 shadow-[0_12px_28px_rgba(56,189,248,0.16)]">
              <Image src={logo} alt="OmegaClips logo" className="h-10 w-auto object-contain" priority />
            </div>
            <div>
              <span className="bg-gradient-to-r from-white via-sky-100 to-sky-300 bg-clip-text text-base font-bold text-transparent">
                OmegaClips
              </span>
              <p className="-mt-0.5 text-[10px] tracking-[0.24em] text-slate-400">Excellent sports intelligence</p>
            </div>
          </Link>
        </div>

        <nav className="flex items-center gap-2">
          <Link href="/" className="btn--ghost btn text-xs">
            Home
          </Link>
          <Link href="/demo" className="btn--ghost btn text-xs">
            Demo
          </Link>
          
          {user && (
            <>
              <Link href="/billing" className="btn--ghost btn text-xs">
                Billing
              </Link>
              <Link href="/settings" className="btn--ghost btn text-xs">
                Settings
              </Link>
              <Link href="/upload" className="btn--primary btn text-xs">
                <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
                </svg>
                New Job
              </Link>
            </>
          )}
          
          <AuthStatus />
        </nav>
      </div>
    </header>
  );
}
