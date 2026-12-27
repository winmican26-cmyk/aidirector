'use client';

import { useAuth } from '@/lib/AuthContext';
import HeroLanding from '@/components/HeroLanding';
import UserDashboard from '@/components/UserDashboard';
import { Loader2 } from 'lucide-react';

export default function HomePage() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#020617]">
        <Loader2 className="w-8 h-8 text-sky-500/50 animate-spin" />
      </div>
    );
  }

  if (user) {
    return <UserDashboard />;
  }

  return <HeroLanding />;
}
