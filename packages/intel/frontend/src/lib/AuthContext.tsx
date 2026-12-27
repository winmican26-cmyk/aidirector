'use client';

import React, { createContext, useContext, useEffect, useState } from 'react';

type SessionUser = {
  user_id: string;
  email: string;
  display_name?: string | null;
  plan: string;
  credits_remaining: number;
};

interface AuthContextType {
  user: SessionUser | null;
  loading: boolean;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<SessionUser | null>(null);
  const [loading, setLoading] = useState(true);

  async function loadSession() {
    try {
      const res = await fetch('/api/auth/session', { cache: 'no-store' });
      if (!res.ok) {
        setUser(null);
        return;
      }
      const data = await res.json();
      setUser(data.user || null);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadSession();
    const handleAuthChanged = () => {
      setLoading(true);
      void loadSession();
    };
    window.addEventListener('omegaclips-auth-changed', handleAuthChanged);
    return () => window.removeEventListener('omegaclips-auth-changed', handleAuthChanged);
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, refresh: loadSession }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
