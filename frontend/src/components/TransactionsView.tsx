"use client";

import React, { useEffect, useState } from "react";
import { ArrowLeftRight, Plus, Search, Split, Trash2 } from "lucide-react";
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatCategoryLabel, formatMoney, formatShortDate } from "@/lib/format";
import { DateRangeControl, DateRangeValue, presetToDates } from "@/components/DateRangeControl";

const TX_RANGE_PRESETS = [
  { label: "ALL", months: 0 },
  { label: "3M", months: 3 },
  { label: "6M", months: 6 },
  { label: "12M", months: 12 },
  { label: "YTD", months: new Date().getMonth() + 1 },
];

interface TransactionsViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
}

export function TransactionsView({ displayCurrency, regionFilter }: TransactionsViewProps) {
  const [data, setData] = useState<any>(null);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [categories, setCategories] = useState<any[]>([]);
  const [search, setSearch] = useState("");
  const [accountFilter, setAccountFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [dateRange, setDateRange] = useState<DateRangeValue>({
    label: "ALL",
    months: 0,
    startDate: "",
    endDate: "",
  });
  const [uncatOnly, setUncatOnly] = useState(false);
  const [hideTransfers, setHideTransfers] = useState(false);
  const [page, setPage] = useState(1);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkCatId, setBulkCatId] = useState("");
  const [splitTx, setSplitTx] = useState<any>(null);
  const [splitRows, setSplitRows] = useState<Array<{ category_id: string; amount: string; notes: string }>>([]);
  const [showAdd, setShowAdd] = useState(false);
  const [newTx, setNewTx] = useState({
    account_id: "",
    posted_date: new Date().toISOString().slice(0, 10),
    merchant_name: "",
    amount: "",
    category_id: "",
    notes: "",
  });
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  async function loadMeta() {
    const [accts, cats] = await Promise.all([
      api.listAccounts(displayCurrency, "ALL"),
      api.listCategories(),
    ]);
    setAccounts(accts);
    setCategories(cats);
    if (accts.length > 0 && !newTx.account_id) {
      setNewTx((prev) => ({ ...prev, account_id: accts[0].id }));
    }
  }

  async function loadTxs() {
    const resolvedDates =
      dateRange.label === "Custom"
        ? { startDate: dateRange.startDate, endDate: dateRange.endDate }
        : presetToDates(dateRange.label, dateRange.months);
    const res = await api.listTransactions({
      search,
      account_id: accountFilter || undefined,
      category_id: categoryFilter || undefined,
      start_date: resolvedDates.startDate || undefined,
      end_date: resolvedDates.endDate || undefined,
      uncategorized_only: uncatOnly,
      hide_transfers: hideTransfers,
      currency_filter: regionFilter,
      display_currency: displayCurrency,
      page,
      page_size: 40,
    });
    setData(res);
  }

  useEffect(() => {
    loadMeta();
  }, [displayCurrency]);

  useEffect(() => {
    loadTxs();
  }, [
    search,
    accountFilter,
    categoryFilter,
    dateRange.label,
    dateRange.months,
    dateRange.startDate,
    dateRange.endDate,
    uncatOnly,
    hideTransfers,
    regionFilter,
    displayCurrency,
    page,
  ]);

  async function handleInlineCategory(txId: string, catId: string) {
    await api.updateTransaction(
      txId,
      catId ? { category_id: catId } : { clear_category: true },
      displayCurrency
    );
    loadTxs();
  }

  async function handleBulkCategorize() {
    if (!selectedIds.length || !bulkCatId) return;
    await api.bulkUpdateTransactions({ transaction_ids: selectedIds, category_id: bulkCatId });
    setSelectedIds([]);
    setBulkCatId("");
    loadTxs();
  }

  async function handleAutoPair() {
    const res = await api.pairTransfers();
    setStatusMsg(`Auto-paired ${res.transfers_paired} cross-account transfer(s).`);
    loadTxs();
  }

  function openSplit(tx: any) {
    setSplitTx(tx);
    if (tx.splits && tx.splits.length > 0) {
      setSplitRows(
        tx.splits.map((s: any) => ({
          category_id: s.category_id || "",
          amount: String(s.amount),
          notes: s.notes || "",
        }))
      );
    } else {
      const half = (Number(tx.amount) / 2).toFixed(2);
      const rest = (Number(tx.amount) - Number(half)).toFixed(2);
      setSplitRows([
        { category_id: tx.category_id || "", amount: half, notes: "" },
        { category_id: "", amount: rest, notes: "" },
      ]);
    }
  }

  async function saveSplits(e: React.FormEvent) {
    e.preventDefault();
    if (!splitTx) return;
    try {
      await api.setSplits(
        splitTx.id,
        splitRows.map((r) => ({
          category_id: r.category_id || null,
          amount: r.amount,
          notes: r.notes || null,
        })),
        displayCurrency
      );
      setSplitTx(null);
      loadTxs();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save splits");
    }
  }

  async function handleCreateTx(e: React.FormEvent) {
    e.preventDefault();
    await api.createTransaction(
      {
        ...newTx,
        category_id: newTx.category_id || null,
      },
      displayCurrency
    );
    setShowAdd(false);
    setNewTx((prev) => ({ ...prev, merchant_name: "", amount: "", notes: "" }));
    loadTxs();
  }

  return (
    <div className="space-y-5">
      {/* Filter & Actions Bar */}
      <div className="vf-card p-4 space-y-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2" style={{ color: "var(--vf-ink-muted)" }} />
            <input
              className="vf-input w-full pl-9"
              placeholder="Search merchant, description, or account..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
            />
          </div>

          <select
            className="vf-input"
            value={accountFilter}
            onChange={(e) => {
              setAccountFilter(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Accounts</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} ({a.currency})
              </option>
            ))}
          </select>

          <select
            className="vf-input"
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {formatCategoryLabel(c, { includeGroup: true })}
              </option>
            ))}
          </select>

          <label className="flex items-center gap-1.5 text-xs cursor-pointer select-none px-2">
            <input type="checkbox" checked={uncatOnly} onChange={(e) => setUncatOnly(e.target.checked)} />
            Uncategorized
          </label>
          <label className="flex items-center gap-1.5 text-xs cursor-pointer select-none px-2">
            <input type="checkbox" checked={hideTransfers} onChange={(e) => setHideTransfers(e.target.checked)} />
            Hide Transfers
          </label>

          <button onClick={handleAutoPair} className="vf-btn-secondary text-xs py-2">
            <ArrowLeftRight className="w-3.5 h-3.5" /> Pair Transfers
          </button>
          <button onClick={() => setShowAdd(true)} className="vf-btn-primary text-xs py-2">
            <Plus className="w-3.5 h-3.5" /> Manual Entry
          </button>
        </div>

        {/* Date Range Strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t" style={{ borderColor: "var(--vf-border)" }}>
          <DateRangeControl
            presets={TX_RANGE_PRESETS}
            value={dateRange}
            onChange={(next) => {
              setDateRange(next);
              setPage(1);
            }}
            variant="segmented"
          />
        </div>

        {/* Summary + Bulk Action Strip */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t text-xs" style={{ borderColor: "var(--vf-border)" }}>
          {data && (
            <div className="flex items-center gap-5 tabular-nums">
              <span style={{ color: "var(--vf-ink-muted)" }}>{data.total} matching transactions</span>
              <span style={{ color: "var(--vf-positive)" }}>
                Inflow: {formatMoney(data.total_inflow, displayCurrency)}
              </span>
              <span style={{ color: "var(--vf-ink-secondary)" }}>
                Outflow: {formatMoney(data.total_outflow, displayCurrency)}
              </span>
            </div>
          )}

          {selectedIds.length > 0 && (
            <div className="flex items-center gap-2">
              <span className="font-medium">{selectedIds.length} selected:</span>
              <select className="vf-input text-xs py-1" value={bulkCatId} onChange={(e) => setBulkCatId(e.target.value)}>
                <option value="">Assign category...</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {formatCategoryLabel(c)}
                  </option>
                ))}
              </select>
              <button onClick={handleBulkCategorize} className="vf-btn-primary text-xs py-1 px-3">
                Apply
              </button>
            </div>
          )}
        </div>

        {statusMsg && (
          <div className="text-xs px-3 py-2 rounded-lg" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
            {statusMsg}
          </div>
        )}
      </div>

      {/* Ledger Table */}
      <div className="vf-card overflow-x-auto">
        <table className="vf-table w-full">
          <thead>
            <tr>
              <th className="w-8">
                <input
                  type="checkbox"
                  checked={data?.items?.length > 0 && selectedIds.length === data.items.length}
                  onChange={(e) =>
                    setSelectedIds(e.target.checked ? data.items.map((t: any) => t.id) : [])
                  }
                />
              </th>
              <th>Date</th>
              <th>Merchant</th>
              <th>Account</th>
              <th>Category</th>
              <th className="text-right">Amount</th>
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {data?.items?.map((tx: any) => (
              <tr key={tx.id}>
                <td>
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(tx.id)}
                    onChange={(e) =>
                      setSelectedIds((prev) =>
                        e.target.checked ? [...prev, tx.id] : prev.filter((id) => id !== tx.id)
                      )
                    }
                  />
                </td>
                <td className="tabular-nums whitespace-nowrap text-xs" style={{ color: "var(--vf-ink-secondary)" }}>
                  {formatShortDate(tx.posted_date)}
                </td>
                <td className="max-w-[260px]">
                  <div className="font-medium truncate flex items-center gap-1.5">
                    {tx.merchant_name}
                    {tx.is_transfer && (
                      <span
                        className="vf-badge text-[10px]"
                        style={{ backgroundColor: "var(--vf-surface-subtle)", color: "var(--vf-ink-muted)" }}
                      >
                        Transfer
                      </span>
                    )}
                    {tx.splits?.length > 0 && (
                      <span
                        className="vf-badge text-[10px]"
                        style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
                      >
                        Split ({tx.splits.length})
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] truncate" style={{ color: "var(--vf-ink-muted)" }}>
                    {tx.raw_description}
                  </div>
                </td>
                <td className="text-xs whitespace-nowrap" style={{ color: "var(--vf-ink-secondary)" }}>
                  {tx.account_name}
                </td>
                <td>
                  <select
                    className="vf-input text-xs py-1 px-2 max-w-[180px]"
                    value={tx.category_id || ""}
                    onChange={(e) => handleInlineCategory(tx.id, e.target.value)}
                  >
                    <option value="">Uncategorized</option>
                    {categories.map((c) => (
                      <option key={c.id} value={c.id}>
                        {formatCategoryLabel(c)}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="text-right tabular-nums whitespace-nowrap">
                  <div
                    className="font-semibold"
                    style={{
                      color: tx.is_transfer
                        ? "var(--vf-ink-muted)"
                        : Number(tx.amount) > 0
                        ? "var(--vf-positive)"
                        : "var(--vf-ink)",
                    }}
                  >
                    {formatMoney(tx.amount, tx.currency, { signed: Number(tx.amount) > 0 })}
                  </div>
                  {tx.currency !== displayCurrency && (
                    <div className="text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                      ≈ {formatMoney(tx.display_amount, displayCurrency)}
                    </div>
                  )}
                </td>
                <td className="text-right whitespace-nowrap">
                  <button
                    title="Split transaction"
                    onClick={() => openSplit(tx)}
                    className="vf-btn-secondary p-1.5 mr-1"
                  >
                    <Split className="w-3.5 h-3.5" />
                  </button>
                  <button
                    title="Delete transaction"
                    onClick={async () => {
                      await api.deleteTransaction(tx.id);
                      loadTxs();
                    }}
                    className="vf-btn-secondary p-1.5"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </td>
              </tr>
            ))}
            {data?.items?.length === 0 && (
              <tr>
                <td colSpan={7} className="text-center py-10 text-sm" style={{ color: "var(--vf-ink-muted)" }}>
                  No transactions match your current filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>

        {data && data.total > data.page_size && (
          <div className="flex items-center justify-between px-4 py-3 border-t text-xs" style={{ borderColor: "var(--vf-border)" }}>
            <span style={{ color: "var(--vf-ink-muted)" }}>
              Page {data.page} of {Math.ceil(data.total / data.page_size)}
            </span>
            <div className="flex gap-2">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="vf-btn-secondary text-xs py-1 px-3"
              >
                Previous
              </button>
              <button
                disabled={page * data.page_size >= data.total}
                onClick={() => setPage((p) => p + 1)}
                className="vf-btn-secondary text-xs py-1 px-3"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Split Transaction Modal */}
      {splitTx && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-lg p-6">
            <h3 className="text-base font-semibold mb-1">Split Transaction</h3>
            <p className="text-xs mb-4 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
              {splitTx.merchant_name} · Total: {formatMoney(splitTx.amount, splitTx.currency)}
            </p>
            <form onSubmit={saveSplits} className="space-y-3">
              {splitRows.map((row, idx) => (
                <div key={idx} className="grid grid-cols-12 gap-2 items-center">
                  <select
                    className="vf-input col-span-5 text-xs"
                    value={row.category_id}
                    onChange={(e) =>
                      setSplitRows((rows) =>
                        rows.map((r, i) => (i === idx ? { ...r, category_id: e.target.value } : r))
                      )
                    }
                  >
                    <option value="">Select category</option>
                    {categories.map((c) => (
                      <option key={c.id} value={c.id}>
                        {formatCategoryLabel(c)}
                      </option>
                    ))}
                  </select>
                  <input
                    className="vf-input col-span-3 text-xs tabular-nums"
                    type="number"
                    step="0.01"
                    value={row.amount}
                    onChange={(e) =>
                      setSplitRows((rows) =>
                        rows.map((r, i) => (i === idx ? { ...r, amount: e.target.value } : r))
                      )
                    }
                  />
                  <input
                    className="vf-input col-span-4 text-xs"
                    placeholder="Note"
                    value={row.notes}
                    onChange={(e) =>
                      setSplitRows((rows) =>
                        rows.map((r, i) => (i === idx ? { ...r, notes: e.target.value } : r))
                      )
                    }
                  />
                </div>
              ))}
              <button
                type="button"
                onClick={() => setSplitRows((r) => [...r, { category_id: "", amount: "0.00", notes: "" }])}
                className="text-xs font-medium"
                style={{ color: "var(--vf-brand)" }}
              >
                + Add split line
              </button>
              <div className="flex justify-end gap-2 pt-3">
                <button type="button" onClick={() => setSplitTx(null)} className="vf-btn-secondary">
                  Cancel
                </button>
                <button type="submit" className="vf-btn-primary">
                  Save Splits
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Manual Transaction Modal */}
      {showAdd && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-md p-6">
            <h3 className="text-base font-semibold mb-4">Add Manual Transaction</h3>
            <form onSubmit={handleCreateTx} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium mb-1">Account</label>
                <select
                  className="vf-input w-full"
                  value={newTx.account_id}
                  onChange={(e) => setNewTx({ ...newTx, account_id: e.target.value })}
                >
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} ({a.currency})
                    </option>
                  ))}
                </select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">Date</label>
                  <input
                    type="date"
                    className="vf-input w-full"
                    value={newTx.posted_date}
                    onChange={(e) => setNewTx({ ...newTx, posted_date: e.target.value })}
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Amount (- spend / + income)</label>
                  <input
                    type="number"
                    step="0.01"
                    className="vf-input w-full tabular-nums"
                    placeholder="-42.50"
                    value={newTx.amount}
                    onChange={(e) => setNewTx({ ...newTx, amount: e.target.value })}
                    required
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Merchant</label>
                <input
                  className="vf-input w-full"
                  placeholder="Trader Joe's"
                  value={newTx.merchant_name}
                  onChange={(e) => setNewTx({ ...newTx, merchant_name: e.target.value })}
                  required
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Category</label>
                <select
                  className="vf-input w-full"
                  value={newTx.category_id}
                  onChange={(e) => setNewTx({ ...newTx, category_id: e.target.value })}
                >
                  <option value="">Auto-categorize via rules</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {formatCategoryLabel(c)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowAdd(false)} className="vf-btn-secondary">
                  Cancel
                </button>
                <button type="submit" className="vf-btn-primary">
                  Add Transaction
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
