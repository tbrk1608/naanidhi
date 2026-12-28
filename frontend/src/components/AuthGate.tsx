"use client";

import React, { useState } from "react";
import { Lock, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";

interface AuthGateProps {
  onUnlocked: () => void;
}

export function AuthGate({ onUnlocked }: AuthGateProps) {
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await api.unlock(passphrase);
      onUnlocked();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to unlock vault.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-6">
      <div className="vf-card w-full max-w-md p-8">
        <div className="flex items-center gap-3 mb-6">
          <div
            className="w-10 h-10 rounded-xl flex items-center justify-center"
            style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
          >
            <Lock className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight">VaultFlow</h1>
            <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
              Private Local Personal Finance
            </p>
          </div>
        </div>

        <p className="text-sm mb-5" style={{ color: "var(--vf-ink-secondary)" }}>
          Enter your local passphrase to unlock your financial ledger. All data stays strictly inside your Docker volume.
        </p>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="vault-passphrase" className="block text-xs font-medium mb-1.5" style={{ color: "var(--vf-ink-secondary)" }}>
              Local Passphrase
            </label>
            <input
              id="vault-passphrase"
              type="password"
              value={passphrase}
              onChange={(e) => setPassphrase(e.target.value)}
              placeholder="Enter passphrase"
              className="vf-input w-full"
              autoFocus
              required
            />
          </div>

          {error && (
            <div
              className="text-xs px-3 py-2 rounded-lg"
              style={{ backgroundColor: "var(--vf-negative-soft)", color: "var(--vf-negative)" }}
            >
              {error}
            </div>
          )}

          <button type="submit" disabled={loading} className="vf-btn-primary w-full py-2.5">
            <ShieldCheck className="w-4 h-4" />
            {loading ? "Unlocking..." : "Unlock Vault"}
          </button>
        </form>
      </div>
    </div>
  );
}
