import type { Metadata } from 'next';
import Image from 'next/image';
import Link from 'next/link';
import './globals.css';
import './pricing.css';
import logo from './logo.png';
import { AuthProvider } from '@/lib/AuthContext';
import Navbar from './Navbar';

export const metadata: Metadata = {
  title: 'OmegaClips - Cinematic Highlight Engine',
  description: 'AI-powered sports highlight generation with a cinematic review and export workspace',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen antialiased bg-[#010203]">
        <AuthProvider>
          <div className="app-cinematic-background" />
          <Navbar />

          <main className="relative z-10 mx-auto max-w-7xl px-6 py-8">{children}</main>

          <footer className="relative z-10 mt-16 border-t border-white/8 py-6">
            <div className="mx-auto max-w-7xl px-6">
              <div className="flex items-center justify-between text-xs text-slate-500">
                <Link href="/" className="flex items-center gap-3 text-xs text-slate-500 transition-colors hover:text-sky-100">
                  <Image src={logo} alt="OmegaClips logo" className="h-9 w-auto object-contain" />
                  <span>OmegaClips - Excellent sports intelligence</span>
                </Link>
                <p>Built for polished motion</p>
              </div>
            </div>
          </footer>
        </AuthProvider>
      </body>
    </html>
  );
}

