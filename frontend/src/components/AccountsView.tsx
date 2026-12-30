"use client";

import React, { useEffect, useState } from "react";
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Building2, CreditCard, Landmark, Merge, Pencil, Plus, Trash2, TrendingUp } from "lucide-react";
import { api, CurrencyItem, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatMoney, formatShortDate } from "@/lib/format";
import { InfoTooltip } from "@/components/InfoTooltip";
import { DateRangeControl, DateRangeValue, presetToDates } from "@/components/DateRangeControl";

interface AccountsViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
  currencies?: CurrencyItem[];
}

const ACCOUNTS_RANGE_PRESETS = [
  { label: "3M", months: 3 },
  { label: "6M", months: 6 },
  { label: "12M", months: 12 },
  { label: "YTD", months: new Date().getMonth() + 1 },
  { label: "24M", months: 24 },
];

const GROUP_META: Record<string, { label: string; types: string[]; icon: any }> = {
  cash: { label: "Cash & Savings", types: ["checking", "savings"], icon: Landmark },
  investments: { label: "Investments", types: ["investment"], icon: TrendingUp },
  credit: { label: "Credit Cards", types: ["credit"], icon: CreditCard },
  other: { label: "Loans & Assets", types: ["loan", "asset"], icon: Building2 },
};

export function AccountsView({ displayCurrency, regionFilter, currencies }: AccountsViewProps) {
  const currencyOptions: Array<{ code: string; symbol: string }> =
    currencies && currencies.length > 0
      ? currencies
      : [
          { code: "USD", symbol: "$" },
          { code: "INR", symbol: "₹" },
        ];
  const [accounts, setAccounts] = useState<any[]>([]);
  const [institutions, setInstitutions] = useState<any[]>([]);
  const [nw, setNw] = useState<any>(null);
  const [dateRange, setDateRange] = useState<DateRangeValue>({
    label: "6M",
    months: 6,
    startDate: "",
    endDate: "",
  });
  const [showAdd, setShowAdd] = useState(false);
  const [editingAcc, setEditingAcc] = useState<{
    id: string;
    name: string;
    type: string;
    currency: string;
    mask_last4: string;
    current_balance: string;
    include_in_net_worth: boolean;
  } | null>(null);
  const [mergeSource, setMergeSource] = useState<any | null>(null);
  const [mergeTargetId, setMergeTargetId] = useState<string>("");
  const [confirmDelete, setConfirmDelete] = useState<{ id: string; name: string; txCount: number } | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  const [newAcc, setNewAcc] = useState({
    institution_id: "",
    name: "",
    type: "checking",
    mask_last4: "",
    current_balance: "0.00",
    currency: "USD",
  });
  const [customInstName, setCustomInstName] = useState("");

  async function load() {
    const resolved =
      dateRange.label === "Custom"
        ? { startDate: dateRange.startDate || undefined, endDate: dateRange.endDate || undefined }
        : dateRange.label === "YTD"
        ? presetToDates("YTD", dateRange.months)
        : {};
    const [accts, insts, netWorth] = await Promise.all([
      api.listAccounts(displayCurrency, regionFilter),
      api.listInstitutions(),
      api.getNetWorth(displayCurrency, regionFilter, dateRange.months, {
        startDate: resolved.startDate,
        endDate: resolved.endDate,
      }),
    ]);
    setAccounts(accts);
    setInstitutions(insts);
    setNw(netWorth);
    if (insts.length > 0 && !newAcc.institution_id) {
      setNewAcc((prev) => ({ ...prev, institution_id: insts[0].id }));
    }
  }

  useEffect(() => {
    load();
  }, [
    displayCurrency,
    regionFilter,
    dateRange.label,
    dateRange.months,
    dateRange.startDate,
    dateRange.endDate,
  ]);

  async function handleCreateAccount(e: React.FormEvent) {
    e.preventDefault();
    setActionError(null);
    setActionSuccess(null);
    try {
      let targetInstId = newAcc.institution_id;
      if (targetInstId === "__custom__") {
        const trimmed = customInstName.trim();
        if (!trimmed) {
          setActionError("Please enter a custom institution name.");
          return;
        }
        const existing = institutions.find(
          (i) => i.name.trim().toLowerCase() === trimmed.toLowerCase()
        );
        if (existing) {
          targetInstId = existing.id;
        } else {
          const createdInst = await api.createInstitution({
            name: trimmed,
            parser_preset: "custom",
            default_currency: newAcc.currency,
            country: newAcc.currency === "INR" ? "IN" : "US",
            logo_color: "#475569",
          });
          targetInstId = createdInst.id;
        }
      }
      await api.createAccount({ ...newAcc, institution_id: targetInstId }, displayCurrency);
      setShowAdd(false);
      setCustomInstName("");
      setNewAcc((prev) => ({
        ...prev,
        institution_id: targetInstId,
        name: "",
        mask_last4: "",
        current_balance: "0.00",
      }));
      load();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to create account.");
    }
  }

  function startEditAccount(acc: any) {
    setActionError(null);
    setActionSuccess(null);
    setEditingAcc({
      id: acc.id,
      name: acc.name || "",
      type: acc.type || "checking",
      currency: acc.currency || "USD",
      mask_last4: acc.mask_last4 || "",
      current_balance: String(acc.current_balance ?? "0.00"),
      include_in_net_worth: acc.include_in_net_worth !== false,
    });
  }

  async function handleUpdateAccount(e: React.FormEvent) {
    e.preventDefault();
    if (!editingAcc) return;
    setActionError(null);
    setActionSuccess(null);
    try {
      await api.updateAccount(
        editingAcc.id,
        {
          name: editingAcc.name.trim(),
          type: editingAcc.type,
          currency: editingAcc.currency,
          mask_last4: editingAcc.mask_last4.trim() || null,
          current_balance: editingAcc.current_balance,
          include_in_net_worth: editingAcc.include_in_net_worth,
        },
        displayCurrency
      );
      setEditingAcc(null);
      load();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to update account.");
    }
  }

  function startMergeAccount(acc: any) {
    setActionError(null);
    setActionSuccess(null);
    setMergeSource(acc);
    const candidates = accounts.filter((a) => a.id !== acc.id);
    const sameInst = candidates.find((a) => a.institution_id === acc.institution_id);
    const sameType = candidates.find((a) => a.type === acc.type);
    setMergeTargetId((sameInst || sameType || candidates[0])?.id || "");
  }

  async function handleMergeAccount(e: React.FormEvent) {
    e.preventDefault();
    if (!mergeSource || !mergeTargetId) return;
    setActionError(null);
    setActionSuccess(null);
    try {
      const res = await api.mergeAccount(mergeSource.id, mergeTargetId);
      setMergeSource(null);
      setMergeTargetId("");
      setActionSuccess(
        `Merged "${res.source_name}" into "${res.target_name}" (${res.transactions_moved} txns, ${res.holdings_moved} holdings, ${res.snapshots_moved} snapshots moved).`
      );
      load();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to merge accounts.");
      setMergeSource(null);
    }
  }

  async function handleDeleteAccount() {
    if (!confirmDelete) return;
    setActionError(null);
    setActionSuccess(null);
    try {
      await api.deleteAccount(confirmDelete.id);
      setConfirmDelete(null);
      load();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to delete account.");
      setConfirmDelete(null);
    }
  }

  return (
    <div className="space-y-6">
      {actionSuccess && (
        <div
          className="vf-card p-3.5 text-xs flex items-center justify-between gap-3"
          style={{ backgroundColor: "var(--vf-positive-soft)", color: "var(--vf-positive)" }}
        >
          <span>{actionSuccess}</span>
          <button onClick={() => setActionSuccess(null)} className="font-semibold cursor-pointer">
            Dismiss
          </button>
        </div>
      )}
      {actionError && (
        <div
          className="vf-card p-3.5 text-xs flex items-center justify-between gap-3"
          style={{ backgroundColor: "var(--vf-negative-soft)", color: "var(--vf-negative)" }}
        >
          <span>{actionError}</span>
          <button onClick={() => setActionError(null)} className="underline text-[11px] cursor-pointer">
            Dismiss
          </button>
        </div>
      )}
      {/* Net Worth Header & Chart */}
      {nw && (
        <div className="vf-card p-6">
          <div className="flex flex-wrap items-center justify-between gap-4 mb-5">
            <div>
              <div className="text-xs font-medium uppercase tracking-wider flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
                <span>Total Net Worth</span>
                <InfoTooltip align="left" text="What you own (Assets) minus what you owe (Liabilities) across all accounts." />
              </div>
              <div className="text-3xl font-semibold tracking-tight tabular-nums mt-1">
                {formatMoney(nw.net_worth, displayCurrency)}
              </div>
              <div className="text-xs mt-1.5 flex gap-4 tabular-nums" style={{ color: "var(--vf-ink-secondary)" }}>
                <span className="inline-flex items-center gap-1">
                  Assets: {formatMoney(nw.total_assets, displayCurrency)}
                  <InfoTooltip align="left" text="Checking, savings, investments, and manual assets (like gold, cash, or property)." />
                </span>
                <span className="inline-flex items-center gap-1">
                  Liabilities: {formatMoney(nw.total_liabilities, displayCurrency)}
                  <InfoTooltip text="Balances you owe, such as credit cards, loans, and mortgages." />
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <DateRangeControl
                presets={ACCOUNTS_RANGE_PRESETS}
                value={dateRange}
                onChange={setDateRange}
                variant="buttons"
              />
              <button onClick={() => setShowAdd(true)} className="vf-btn-primary text-xs py-1.5 px-3">
                <Plus className="w-3.5 h-3.5" /> Add Account
              </button>
            </div>
          </div>

          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={nw.history} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="acctNwGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#0f766e" stopOpacity={0.22} />
                    <stop offset="95%" stopColor="#0f766e" stopOpacity={0.01} />
                  </linearGradient>
                </defs>
                <XAxis
                  dataKey="date"
                  tickFormatter={(v) => formatShortDate(v)}
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tickFormatter={(v) => formatMoney(v, displayCurrency, { compact: true })}
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                  width={70}
                />
                <Tooltip
                  formatter={(value: any, name: any) => [
                    formatMoney(Number(value), displayCurrency),
                    name === "net_worth" ? "Net Worth" : name,
                  ]}
                  labelFormatter={(l) => formatShortDate(String(l))}
                  contentStyle={{
                    backgroundColor: "var(--vf-surface)",
                    borderColor: "var(--vf-border)",
                    borderRadius: 10,
                    fontSize: 12,
                  }}
                />
                <Area type="monotone" dataKey="net_worth" stroke="#0f766e" strokeWidth={2.2} fill="url(#acctNwGrad)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Grouped Accounts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {Object.entries(GROUP_META).map(([key, meta]) => {
          const groupAccts = accounts.filter((a) => meta.types.includes(a.type));
          if (groupAccts.length === 0) return null;
          const Icon = meta.icon;
          const groupTotal = groupAccts.reduce((sum, a) => sum + Number(a.display_balance), 0);

          return (
            <div key={key} className="vf-card p-5">
              <div className="flex items-center justify-between pb-3 mb-3 border-b" style={{ borderColor: "var(--vf-border)" }}>
                <div className="flex items-center gap-2">
                  <Icon className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
                  <h3 className="font-semibold text-sm">{meta.label}</h3>
                  <span className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    ({groupAccts.length})
                  </span>
                </div>
                <span className="font-semibold text-sm tabular-nums">
                  {formatMoney(groupTotal, displayCurrency)}
                </span>
              </div>

              <div className="space-y-3">
                {groupAccts.map((acc) => (
                  <div key={acc.id} className="flex items-center justify-between gap-3 py-1.5">
                    <div className="flex items-center gap-3 min-w-0">
                      <span
                        className="w-2.5 h-8 rounded-full shrink-0"
                        style={{ backgroundColor: acc.institution_color }}
                      />
                      <div className="min-w-0">
                        <div className="font-medium text-sm truncate">
                          {acc.name}{" "}
                          {acc.mask_last4 && (
                            <span className="text-xs font-normal" style={{ color: "var(--vf-ink-muted)" }}>
                              ••••{acc.mask_last4}
                            </span>
                          )}
                        </div>
                        <div className="text-xs flex items-center gap-2" style={{ color: "var(--vf-ink-muted)" }}>
                          <span>{acc.institution_name}</span>
                          <span>·</span>
                          <span>{acc.transaction_count} txns</span>
                          {acc.days_since_import !== null && (
                            <>
                              <span>·</span>
                              <span>Updated {acc.days_since_import}d ago</span>
                            </>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="text-right shrink-0 flex items-center gap-2">
                      <div className="mr-1">
                        <div className="font-semibold text-sm tabular-nums">
                          {formatMoney(acc.current_balance, acc.currency)}
                        </div>
                        {acc.currency !== displayCurrency && (
                          <div className="text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                            ≈ {formatMoney(acc.display_balance, displayCurrency)}
                          </div>
                        )}
                      </div>
                      {accounts.length >= 2 && (
                        <button
                          title="Merge into another account"
                          onClick={() => startMergeAccount(acc)}
                          className="vf-btn-secondary p-1.5"
                        >
                          <Merge className="w-3.5 h-3.5" />
                        </button>
                      )}
                      <button
                        title="Edit account"
                        onClick={() => startEditAccount(acc)}
                        className="vf-btn-secondary p-1.5"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                      <button
                        title="Delete account"
                        onClick={() =>
                          setConfirmDelete({
                            id: acc.id,
                            name: acc.name,
                            txCount: acc.transaction_count || 0,
                          })
                        }
                        className="vf-btn-secondary p-1.5"
                        style={{ color: "var(--vf-negative)" }}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      {/* Add Account Modal */}
      {showAdd && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-md p-6">
            <h3 className="text-base font-semibold mb-4">Add Account</h3>
            <form onSubmit={handleCreateAccount} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium mb-1">Institution</label>
                <select
                  className="vf-input w-full"
                  value={newAcc.institution_id}
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === "__custom__") {
                      setNewAcc({ ...newAcc, institution_id: val });
                    } else {
                      const inst = institutions.find((i) => i.id === val);
                      setNewAcc({
                        ...newAcc,
                        institution_id: val,
                        currency: inst?.default_currency || "USD",
                      });
                    }
                  }}
                >
                  {institutions.map((inst) => (
                    <option key={inst.id} value={inst.id}>
                      {inst.name} ({inst.default_currency})
                    </option>
                  ))}
                  <option value="__custom__">+ Custom / Other Institution</option>
                </select>
              </div>
              {newAcc.institution_id === "__custom__" && (
                <div>
                  <label className="block text-xs font-medium mb-1">Custom Institution Name</label>
                  <input
                    className="vf-input w-full"
                    placeholder="e.g. HDFC Bank, Citi, Robinhood, Manual"
                    value={customInstName}
                    onChange={(e) => setCustomInstName(e.target.value)}
                    required
                  />
                </div>
              )}
              <div>
                <label className="block text-xs font-medium mb-1">Account Name</label>
                <input
                  className="vf-input w-full"
                  placeholder="e.g. Chase Freedom Unlimited"
                  value={newAcc.name}
                  onChange={(e) => setNewAcc({ ...newAcc, name: e.target.value })}
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">Account Type</label>
                  <select
                    className="vf-input w-full"
                    value={newAcc.type}
                    onChange={(e) => setNewAcc({ ...newAcc, type: e.target.value })}
                  >
                    <option value="checking">Checking</option>
                    <option value="savings">Savings</option>
                    <option value="credit">Credit Card</option>
                    <option value="investment">Investment</option>
                    <option value="loan">Loan</option>
                    <option value="asset">Manual Asset</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Currency</label>
                  <select
                    className="vf-input w-full"
                    value={newAcc.currency}
                    onChange={(e) => setNewAcc({ ...newAcc, currency: e.target.value })}
                  >
                    {currencyOptions.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} ({c.symbol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">Current Balance</label>
                  <input
                    className="vf-input w-full tabular-nums"
                    type="number"
                    step="0.01"
                    value={newAcc.current_balance}
                    onChange={(e) => setNewAcc({ ...newAcc, current_balance: e.target.value })}
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Last 4 Digits (optional)</label>
                  <input
                    className="vf-input w-full"
                    maxLength={4}
                    placeholder="4821"
                    value={newAcc.mask_last4}
                    onChange={(e) => setNewAcc({ ...newAcc, mask_last4: e.target.value })}
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowAdd(false)} className="vf-btn-secondary">
                  Cancel
                </button>
                <button type="submit" className="vf-btn-primary">
                  Save Account
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Account Modal */}
      {editingAcc && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-md p-6">
            <h3 className="text-base font-semibold mb-1">Edit Account</h3>
            <p className="text-xs mb-4" style={{ color: "var(--vf-ink-muted)" }}>
              Changing the currency also updates existing transactions and snapshots for this account.
            </p>
            <form onSubmit={handleUpdateAccount} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium mb-1">Account Name</label>
                <input
                  className="vf-input w-full"
                  value={editingAcc.name}
                  onChange={(e) => setEditingAcc({ ...editingAcc, name: e.target.value })}
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">Account Type</label>
                  <select
                    className="vf-input w-full"
                    value={editingAcc.type}
                    onChange={(e) => setEditingAcc({ ...editingAcc, type: e.target.value })}
                  >
                    <option value="checking">Checking</option>
                    <option value="savings">Savings</option>
                    <option value="credit">Credit Card</option>
                    <option value="investment">Investment</option>
                    <option value="loan">Loan</option>
                    <option value="asset">Manual Asset</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Currency</label>
                  <select
                    className="vf-input w-full"
                    value={editingAcc.currency}
                    onChange={(e) => setEditingAcc({ ...editingAcc, currency: e.target.value })}
                  >
                    {currencyOptions.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} ({c.symbol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">Current Balance</label>
                  <input
                    className="vf-input w-full tabular-nums"
                    type="number"
                    step="0.01"
                    value={editingAcc.current_balance}
                    onChange={(e) => setEditingAcc({ ...editingAcc, current_balance: e.target.value })}
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Last 4 Digits (optional)</label>
                  <input
                    className="vf-input w-full"
                    maxLength={4}
                    placeholder="4821"
                    value={editingAcc.mask_last4}
                    onChange={(e) => setEditingAcc({ ...editingAcc, mask_last4: e.target.value })}
                  />
                </div>
              </div>
              <label className="flex items-center gap-2 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={editingAcc.include_in_net_worth}
                  onChange={(e) => setEditingAcc({ ...editingAcc, include_in_net_worth: e.target.checked })}
                />
                Include in Net Worth
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setEditingAcc(null)} className="vf-btn-secondary">
                  Cancel
                </button>
                <button type="submit" className="vf-btn-primary">
                  Save Changes
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Merge Accounts Modal */}
      {mergeSource && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-md p-6">
            <h3 className="text-base font-semibold mb-1">Merge Account</h3>
            <p className="text-xs mb-4" style={{ color: "var(--vf-ink-muted)" }}>
              Move all transactions, holdings, balance snapshots, import history, recurring bills, and rules from{" "}
              <strong>{mergeSource.name}</strong> into the account you select below, then remove{" "}
              <strong>{mergeSource.name}</strong>.
            </p>
            <form onSubmit={handleMergeAccount} className="space-y-4">
              <div>
                <label className="block text-xs font-medium mb-1">Keep Account (Merge Into)</label>
                <select
                  className="vf-input w-full text-xs"
                  value={mergeTargetId}
                  onChange={(e) => setMergeTargetId(e.target.value)}
                  required
                >
                  {accounts
                    .filter((a) => a.id !== mergeSource.id)
                    .map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name} ({a.institution_name} · {a.currency} · {a.transaction_count} txns)
                      </option>
                    ))}
                </select>
              </div>
              {(() => {
                const target = accounts.find((a) => a.id === mergeTargetId);
                if (target && target.currency !== mergeSource.currency) {
                  return (
                    <div
                      className="text-xs px-3 py-2 rounded-lg"
                      style={{ backgroundColor: "rgba(217, 119, 6, 0.12)", color: "#b45309" }}
                    >
                      Warning: these accounts have different currencies ({mergeSource.currency} vs{" "}
                      {target.currency}). Make sure both currencies are correct before merging.
                    </div>
                  );
                }
                return null;
              })()}
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    setMergeSource(null);
                    setMergeTargetId("");
                  }}
                  className="vf-btn-secondary"
                >
                  Cancel
                </button>
                <button type="submit" className="vf-btn-primary">
                  <Merge className="w-3.5 h-3.5" /> Merge Accounts
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete Account Confirmation Modal */}
      {confirmDelete && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-sm p-6">
            <h3 className="text-base font-semibold mb-1">Delete Account</h3>
            <p className="text-xs mb-5" style={{ color: "var(--vf-ink-muted)" }}>
              Delete <strong>{confirmDelete.name}</strong>? This will also remove its{" "}
              <strong>{confirmDelete.txCount}</strong> transaction(s) and balance snapshots. This cannot be undone.
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setConfirmDelete(null)} className="vf-btn-secondary">
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeleteAccount}
                className="vf-btn-primary"
                style={{ backgroundColor: "var(--vf-negative)" }}
              >
                <Trash2 className="w-3.5 h-3.5" /> Delete Account
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
