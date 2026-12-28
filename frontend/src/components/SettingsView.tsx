"use client";

import React, { useEffect, useState } from "react";
import { Database, Lock, RefreshCw, Shield, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { formatShortDate } from "@/lib/format";

interface SettingsViewProps {
  onConfigChanged: () => void;
}

export function SettingsView({ onConfigChanged }: SettingsViewProps) {
  const [config, setConfig] = useState<any>(null);
  const [fxRates, setFxRates] = useState<any[]>([]);
  const [auth, setAuth] = useState<any>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [ollamaUrl, setOllamaUrl] = useState("");
  const [ollamaModel, setOllamaModel] = useState("");
  const [fxDate, setFxDate] = useState(new Date().toISOString().slice(0, 10));
  const [fxVal, setFxVal] = useState("86.50");
  const [currPass, setCurrPass] = useState("");
  const [newPass, setNewPass] = useState("");

  async function load() {
    const [cfg, fx, a] = await Promise.all([api.getConfig(), api.listFxRates(), api.authStatus()]);
    setConfig(cfg);
    setFxRates(fx);
    setAuth(a);
    setOllamaUrl(cfg.ollama_base_url);
    setOllamaModel(cfg.ollama_model);
    setFxVal(String(cfg.usd_to_inr_rate));
  }

  useEffect(() => {
    load();
  }, []);

  async function saveOllama(e: React.FormEvent) {
    e.preventDefault();
    await api.updateConfig({ ollama_base_url: ollamaUrl, ollama_model: ollamaModel });
    setStatusMsg("Saved local Ollama configuration.");
    onConfigChanged();
  }

  async function saveFx(e: React.FormEvent) {
    e.preventDefault();
    await api.upsertFxRate({
      rate_date: fxDate,
      base_currency: "USD",
      quote_currency: "INR",
      rate: fxVal,
      source: "manual",
    });
    setStatusMsg(`Saved offline FX rate: 1 USD = ₹${fxVal} (${fxDate}).`);
    await load();
    onConfigChanged();
  }

  async function savePassphrase(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await api.updatePassphrase(currPass || null, newPass || null);
      setCurrPass("");
      setNewPass("");
      setStatusMsg(res.passphrase_enabled ? "Local passphrase lock enabled." : "Passphrase lock removed.");
      await load();
      onConfigChanged();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Unable to update passphrase.");
    }
  }

  return (
    <div className="space-y-6 max-w-4xl">
      {statusMsg && (
        <div className="vf-card p-3.5 text-xs" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
          {statusMsg}
        </div>
      )}

      {/* Offline USD <-> INR FX Rates */}
      <div className="vf-card p-6 space-y-4">
        <div>
          <h2 className="text-base font-semibold">Offline USD ↔ INR Exchange Rates</h2>
          <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
            100% local FX table used to unify Chase/Amex/Fidelity (USD) with IDFC First Bank (INR). Zero external API calls.
          </p>
        </div>

        <form onSubmit={saveFx} className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-xs font-medium mb-1">Effective Date</label>
            <input type="date" className="vf-input" value={fxDate} onChange={(e) => setFxDate(e.target.value)} required />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">1 USD in INR (₹)</label>
            <input
              type="number"
              step="0.01"
              className="vf-input w-36 tabular-nums"
              value={fxVal}
              onChange={(e) => setFxVal(e.target.value)}
              required
            />
          </div>
          <button type="submit" className="vf-btn-primary text-xs">
            Save Rate
          </button>
        </form>

        <div className="overflow-x-auto">
          <table className="vf-table w-full text-xs">
            <thead>
              <tr>
                <th>Date</th>
                <th>Pair</th>
                <th>Rate</th>
                <th>Source</th>
                <th className="text-right">Remove</th>
              </tr>
            </thead>
            <tbody>
              {fxRates.slice(0, 8).map((r) => (
                <tr key={r.id}>
                  <td className="tabular-nums">{formatShortDate(r.rate_date)}</td>
                  <td>{r.base_currency} → {r.quote_currency}</td>
                  <td className="tabular-nums font-semibold">₹{Number(r.rate).toFixed(2)}</td>
                  <td style={{ color: "var(--vf-ink-muted)" }}>{r.source}</td>
                  <td className="text-right">
                    <button
                      onClick={async () => {
                        await api.deleteFxRate(r.id);
                        load();
                      }}
                      className="vf-btn-secondary p-1"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Local Ollama AI Config */}
      <form onSubmit={saveOllama} className="vf-card p-6 space-y-4">
        <div>
          <h2 className="text-base font-semibold">Local Ollama AI Configuration</h2>
          <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
            Connects to Ollama running on your host computer (<code>http://host.docker.internal:11434</code>) for GPU acceleration, or <code>http://ollama:11434</code> if using the Docker profile.
          </p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium mb-1">Ollama Base URL</label>
            <input className="vf-input w-full" value={ollamaUrl} onChange={(e) => setOllamaUrl(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Model Name</label>
            <input className="vf-input w-full" value={ollamaModel} onChange={(e) => setOllamaModel(e.target.value)} placeholder="qwen2.5:7b" />
          </div>
        </div>
        <button type="submit" className="vf-btn-primary text-xs">
          Save Ollama Settings
        </button>
      </form>

      {/* Local Passphrase Lock */}
      <form onSubmit={savePassphrase} className="vf-card p-6 space-y-4">
        <div className="flex items-center gap-2">
          <Lock className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
          <h2 className="text-base font-semibold">Local Vault Passphrase Lock</h2>
        </div>
        <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
          Status: <strong>{auth?.passphrase_enabled ? "Protected by local passphrase" : "Unlocked (no passphrase set)"}</strong>. Leave new passphrase blank to disable lock.
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {auth?.passphrase_enabled && (
            <div>
              <label className="block text-xs font-medium mb-1">Current Passphrase</label>
              <input type="password" className="vf-input w-full" value={currPass} onChange={(e) => setCurrPass(e.target.value)} />
            </div>
          )}
          <div>
            <label className="block text-xs font-medium mb-1">New Passphrase (blank to disable)</label>
            <input type="password" className="vf-input w-full" value={newPass} onChange={(e) => setNewPass(e.target.value)} />
          </div>
        </div>
        <button type="submit" className="vf-btn-primary text-xs">
          <Shield className="w-3.5 h-3.5" /> Update Passphrase Lock
        </button>
      </form>

      {/* Demo Data & Encrypted Backups */}
      <div className="vf-card p-6 space-y-4">
        <div className="flex items-center gap-2">
          <Database className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
          <h2 className="text-base font-semibold">Data Management &amp; Encrypted Local Backups</h2>
        </div>
        <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
          Ready to switch from the 8-bank demo dataset to your real statements? Clear demo data below (your 8 institutions, categories, rules, and FX rates stay saved), or run <code>./scripts/backup.sh</code> for an AES-256 encrypted local backup.
        </p>
        <div className="flex flex-wrap gap-3">
          <button
            onClick={async () => {
              await api.clearDemo();
              setStatusMsg("Cleared all demo accounts and transactions. Ready for your real statements!");
              onConfigChanged();
            }}
            className="vf-btn-secondary text-xs"
          >
            <Trash2 className="w-3.5 h-3.5" /> Clear Demo Data &amp; Start Fresh
          </button>
          <button
            onClick={async () => {
              await api.resetDemo();
              setStatusMsg("Reloaded realistic 6-month 8-bank USD + INR demo dataset.");
              onConfigChanged();
            }}
            className="vf-btn-secondary text-xs"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Reload 8-Bank Demo Dataset
          </button>
        </div>
      </div>
    </div>
  );
}
