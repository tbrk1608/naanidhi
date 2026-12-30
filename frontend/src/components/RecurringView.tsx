"use client";

import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, Pause, Play, RefreshCw, Search, X } from "lucide-react";
import { api, DisplayCurrency } from "@/lib/api";
import { formatMoney, formatShortDate } from "@/lib/format";
import { InfoTooltip } from "@/components/InfoTooltip";
import { SortableTh, useTableSort } from "@/components/SortableTh";

interface RecurringViewProps {
  displayCurrency: DisplayCurrency;
}

export function RecurringView({ displayCurrency }: RecurringViewProps) {
  const [items, setItems] = useState<any[]>([]);
  const [scanning, setScanning] = useState(false);
  const [scanNote, setScanNote] = useState<string | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [cadenceFilter, setCadenceFilter] = useState("");

  async function load() {
    const res = await api.listRecurring(displayCurrency);
    setItems(res);
  }

  useEffect(() => {
    load();
  }, [displayCurrency]);

  async function handleRescan() {
    setScanning(true);
    setScanNote(null);
    setScanError(null);
    try {
      const res = await api.detectRecurring();
      await load();
      const detected = res?.detected_count ?? 0;
      const removed = res?.removed_count ?? 0;
      setScanNote(
        `Re-scan complete: ${detected} active recurring series${removed > 0 ? ` (${removed} stale removed)` : ""}.`
      );
    } catch (err) {
      setScanError(err instanceof Error ? err.message : "Failed to re-scan recurring transactions.");
    } finally {
      setScanning(false);
    }
  }

  async function setStatus(id: string, status: string) {
    await api.updateRecurring(id, { status }, displayCurrency);
    load();
  }

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((r) => {
      if (statusFilter && r.status !== statusFilter) return false;
      if (cadenceFilter && r.cadence !== cadenceFilter) return false;
      if (q) {
        const hay = `${r.merchant_name || ""} ${r.account_name || ""} ${r.category_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [items, search, statusFilter, cadenceFilter]);

  const recSort = useTableSort(
    filteredItems,
    {
      merchant_name: (r: any) => r.merchant_name || "",
      account_name: (r: any) => `${r.account_name || ""} ${r.category_name || ""}`,
      cadence: (r: any) => r.cadence || "",
      next_expected_date: (r: any) => r.next_expected_date || "",
      status: (r: any) => r.status || "",
      display_amount: (r: any) => Number(r.display_amount ?? r.expected_amount ?? 0),
    },
    { key: "next_expected_date", dir: "asc" }
  );

  const priceHikes = items.filter((i) => i.status === "price_changed" && i.price_delta);
  const activeItems = items.filter((i) => i.status !== "paused");
  const mult: Record<string, number> = {
    weekly: 4.33,
    biweekly: 2.17,
    monthly: 1,
    quarterly: 0.333,
    annual: 0.0833,
  };
  const monthlyEst = activeItems.reduce(
    (sum, i) => sum + Number(i.display_amount) * (mult[i.cadence] || 1),
    0
  );

  return (
    <div className="space-y-6">
      {/* Header Summary */}
      <div className="vf-card p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="text-xs font-medium uppercase tracking-wider flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Estimated Monthly Recurring</span>
            <InfoTooltip align="left" text="Expected monthly total for repeating bills and subscriptions detected from your transactions (yearly or quarterly bills are averaged per month)." />
          </div>
          <div className="text-2xl font-semibold tabular-nums mt-1">
            {formatMoney(monthlyEst, displayCurrency)}
            <span className="text-sm font-normal ml-1.5" style={{ color: "var(--vf-ink-muted)" }}>
              / month across {activeItems.length} active bills
            </span>
          </div>
        </div>
        <button onClick={handleRescan} disabled={scanning} className="vf-btn-primary text-xs">
          <RefreshCw className={`w-3.5 h-3.5 ${scanning ? "animate-spin" : ""}`} />
          {scanning ? "Scanning..." : "Re-scan Transactions"}
        </button>
      </div>

      {scanNote && (
        <div
          className="vf-card p-3.5 text-xs flex items-center justify-between gap-2"
          style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
        >
          <span>{scanNote}</span>
          <button onClick={() => setScanNote(null)} className="underline text-[11px] cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {scanError && (
        <div
          className="vf-card p-3.5 text-xs flex items-center justify-between gap-2"
          style={{ backgroundColor: "var(--vf-negative-soft)", color: "var(--vf-negative)" }}
        >
          <span>{scanError}</span>
          <button onClick={() => setScanError(null)} className="underline text-[11px] cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {/* Price Hike Alerts */}
      {priceHikes.length > 0 && (
        <div
          className="vf-card p-5"
          style={{ backgroundColor: "var(--vf-negative-soft)", borderColor: "var(--vf-negative)" }}
        >
          <div className="flex items-center gap-2 font-semibold text-sm mb-2" style={{ color: "var(--vf-negative)" }}>
            <AlertTriangle className="w-4 h-4" /> Subscription Price Change Detected
          </div>
          <div className="space-y-1.5 text-sm">
            {priceHikes.map((h) => (
              <div key={h.id} className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  <strong>{h.merchant_name}</strong> changed from{" "}
                  <span className="tabular-nums">{formatMoney(h.previous_amount, h.currency)}</span> to{" "}
                  <strong className="tabular-nums">{formatMoney(h.expected_amount, h.currency)}</strong> (
                  <span className="tabular-nums">
                    {formatMoney(h.price_delta, h.currency, { signed: true })}
                  </span>
                  )
                </span>
                <button
                  onClick={() => setStatus(h.id, "active")}
                  className="vf-btn-secondary text-xs py-1 px-2.5"
                >
                  Acknowledge
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Recurring Bills Table */}
      <div className="vf-card overflow-x-auto">
        <div className="px-5 py-3.5 border-b flex flex-wrap items-center justify-between gap-2" style={{ borderColor: "var(--vf-border)" }}>
          <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
            {filteredItems.length} of {items.length} recurring series · Click any column header to sort.
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search
                className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
                style={{ color: "var(--vf-ink-muted)" }}
              />
              <input
                type="text"
                className="vf-input text-xs py-1.5 w-44"
                style={{ paddingLeft: "2rem" }}
                placeholder="Search merchant..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select
              className="vf-input text-xs py-1.5"
              value={cadenceFilter}
              onChange={(e) => setCadenceFilter(e.target.value)}
            >
              <option value="">All Cadences</option>
              <option value="weekly">Weekly</option>
              <option value="biweekly">Biweekly</option>
              <option value="monthly">Monthly</option>
              <option value="quarterly">Quarterly</option>
              <option value="annual">Annual</option>
            </select>
            <select
              className="vf-input text-xs py-1.5"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">All Statuses</option>
              <option value="active">Active</option>
              <option value="price_changed">Price Changed</option>
              <option value="paused">Paused</option>
            </select>
          </div>
        </div>
        <table className="vf-table w-full">
          <thead>
            <tr>
              <SortableTh label="Merchant" sortKey="merchant_name" sort={recSort.sort} onToggle={recSort.toggleSort} />
              <SortableTh label="Account & Category" sortKey="account_name" sort={recSort.sort} onToggle={recSort.toggleSort} />
              <SortableTh label="Cadence" sortKey="cadence" sort={recSort.sort} onToggle={recSort.toggleSort} />
              <SortableTh label="Next Expected" sortKey="next_expected_date" sort={recSort.sort} onToggle={recSort.toggleSort} />
              <SortableTh label="Status" sortKey="status" sort={recSort.sort} onToggle={recSort.toggleSort} />
              <SortableTh label="Expected Amount" sortKey="display_amount" sort={recSort.sort} onToggle={recSort.toggleSort} align="right" />
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {recSort.sorted.map((r) => (
              <tr key={r.id}>
                <td>
                  <div className="font-medium">{r.merchant_name}</div>
                  <div className="text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                    Last seen {formatShortDate(r.last_seen_date)} · {Math.round(r.confidence * 100)}% confidence
                  </div>
                </td>
                <td className="text-xs" style={{ color: "var(--vf-ink-secondary)" }}>
                  <div>{r.account_name || "—"}</div>
                  <div style={{ color: "var(--vf-ink-muted)" }}>{r.category_name || "Uncategorized"}</div>
                </td>
                <td className="capitalize text-xs">{r.cadence}</td>
                <td className="tabular-nums text-xs">{formatShortDate(r.next_expected_date)}</td>
                <td>
                  <span
                    className="vf-badge capitalize"
                    style={{
                      backgroundColor:
                        r.status === "price_changed"
                          ? "var(--vf-negative-soft)"
                          : r.status === "paused"
                          ? "var(--vf-surface-subtle)"
                          : "var(--vf-positive-soft)",
                      color:
                        r.status === "price_changed"
                          ? "var(--vf-negative)"
                          : r.status === "paused"
                          ? "var(--vf-ink-muted)"
                          : "var(--vf-positive)",
                    }}
                  >
                    {r.status.replace("_", " ")}
                  </span>
                </td>
                <td className="text-right tabular-nums font-semibold">
                  <div>{formatMoney(r.expected_amount, r.currency)}</div>
                  {r.currency !== displayCurrency && (
                    <div className="text-[11px] font-normal" style={{ color: "var(--vf-ink-muted)" }}>
                      ≈ {formatMoney(r.display_amount, displayCurrency)}
                    </div>
                  )}
                </td>
                <td className="text-right whitespace-nowrap">
                  <button
                    title={r.status === "paused" ? "Resume" : "Pause"}
                    onClick={() => setStatus(r.id, r.status === "paused" ? "active" : "paused")}
                    className="vf-btn-secondary p-1.5 mr-1"
                  >
                    {r.status === "paused" ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                  </button>
                  <button
                    title="Dismiss (not recurring)"
                    onClick={() => setStatus(r.id, "dismissed")}
                    className="vf-btn-secondary p-1.5"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </td>
              </tr>
            ))}
            {filteredItems.length === 0 && (
              <tr>
                <td colSpan={7} className="text-center py-10 text-sm" style={{ color: "var(--vf-ink-muted)" }}>
                  {items.length === 0
                    ? "No recurring series detected yet. Import 2+ months of statements and click Re-scan."
                    : "No recurring bills match your current filter."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
