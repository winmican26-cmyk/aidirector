"use client";

import { useCallback, useEffect, useState } from "react";
import { useApi } from "@/lib/api/runtime";
import type { ApiKey, ApiKeyCreated } from "@/lib/api/types";

export type { ApiKey, ApiKeyCreated };

export function useApiKeys() {
  const { endpoints } = useApi();
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);

    if (!endpoints) {
      // Fixture mode — return empty set gracefully
      setKeys([]);
      setLoading(false);
      return;
    }

    try {
      const data = await endpoints.listApiKeys();
      setKeys(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load API keys");
    } finally {
      setLoading(false);
    }
  }, [endpoints]);

  useEffect(() => { load(); }, [load]);

  const create = useCallback(async (name: string): Promise<ApiKeyCreated> => {
    if (!endpoints) throw new Error("API not available in fixture mode");
    const created = await endpoints.createApiKey(name);
    setKeys((prev) => [created, ...prev]);
    return created;
  }, [endpoints]);

  const revoke = useCallback(async (id: string) => {
    if (!endpoints) throw new Error("API not available in fixture mode");
    await endpoints.revokeApiKey(id);
    setKeys((prev) =>
      prev.map((k) => (k.id === id ? { ...k, revoked_at: new Date().toISOString() } : k))
    );
  }, [endpoints]);

  return { keys, loading, error, create, revoke, reload: load };
}
