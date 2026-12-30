"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeftRight,
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Plus,
  Search,
  Sparkles,
  Split,
  Trash2,
  X,
} from "lucide-react";
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatCategoryLabel, formatMoney, formatShortDate } from "@/lib/format";
import { DateRangeControl, DateRangeValue, presetToDates } from "@/components/DateRangeControl";
import { SortableTh, useTableSort } from "@/components/SortableTh";

const LEAVE_UNCATEGORIZED = "__uncategorized__";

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
  const [learnPrompt, setLearnPrompt] = useState<{
    merchant_name: string;
    category_id: string;
    category_label: string;
    other_count: number;
  } | null>(null);
  const [learningBusy, setLearningBusy] = useState(false);

  // Local AI batch categorization modal state
  const [showAiModal, setShowAiModal] = useState(false);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiApplying, setAiApplying] = useState(false);
  const [aiPage, setAiPage] = useState(1);
  const [aiPageSize, setAiPageSize] = useState(20);
  const [aiTotalPages, setAiTotalPages] = useState(1);
  const [aiMeta, setAiMeta] = useState<{
    ollama_used: boolean;
    ollama_model: string;
    ollama_error: string | null;
    total_uncategorized_merchants: number;
    total_uncategorized_transactions: number;
  } | null>(null);
  const [aiSuggestions, setAiSuggestions] = useState<any[]>([]);
  const [aiCatOverrides, setAiCatOverrides] = useState<Record<string, string>>({});
  const [aiSaveRules, setAiSaveRules] = useState(true);
  const [aiUseLlm, setAiUseLlm] = useState(true);
  const aiAbortRef = useRef<AbortController | null>(null);
  const aiReqIdRef = useRef(0);

  const sortedCategories = useMemo(
    () =>
      [...categories].sort((a, b) =>
        formatCategoryLabel(a).localeCompare(formatCategoryLabel(b), undefined, { sensitivity: "base" })
      ),
    [categories]
  );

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

  const txSort = useTableSort(
    (data?.items || []) as any[],
    {
      posted_date: (t: any) => t.posted_date || "",
      merchant_name: (t: any) => t.merchant_name || "",
      account_name: (t: any) => t.account_name || "",
      category_name: (t: any) => t.category_name || "",
      amount: (t: any) => Number(t.display_amount ?? t.amount ?? 0),
    },
    { key: "posted_date", dir: "desc" }
  );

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

  async function handleInlineCategory(tx: any, catId: string) {
    await api.updateTransaction(
      tx.id,
      catId ? { category_id: catId } : { clear_category: true },
      displayCurrency
    );
    loadTxs();
    if (catId && tx.merchant_name) {
      const cat = categories.find((c) => c.id === catId);
      let otherCount = 0;
      try {
        const res = await api.countMatchingMerchant(tx.merchant_name, tx.id);
        otherCount = res.count || 0;
      } catch {
        otherCount = 0;
      }
      setLearnPrompt({
        merchant_name: tx.merchant_name,
        category_id: catId,
        category_label: cat ? formatCategoryLabel(cat) : "Selected Category",
        other_count: otherCount,
      });
    } else {
      setLearnPrompt(null);
    }
  }

  async function handleLearnMerchant(applyToExisting: boolean, saveRule: boolean) {
    if (!learnPrompt) return;
    setLearningBusy(true);
    try {
      const res = await api.learnMerchant({
        merchant_name: learnPrompt.merchant_name,
        category_id: learnPrompt.category_id,
        apply_to_existing: applyToExisting,
        save_rule: saveRule,
      });
      const parts: string[] = [];
      if (applyToExisting && res.updated_count > 0) {
        parts.push(`updated ${res.updated_count} matching transaction(s)`);
      }
      if (saveRule && res.rule_action !== "none") {
        parts.push(`${res.rule_action} auto-rule for future imports`);
      }
      setStatusMsg(
        `Learned "${learnPrompt.merchant_name}" → ${learnPrompt.category_label}${
          parts.length ? ` (${parts.join(", ")})` : ""
        }.`
      );
      setLearnPrompt(null);
      loadTxs();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save learned mapping.");
    } finally {
      setLearningBusy(false);
    }
  }

  async function fetchAiPage(
    targetPage = 1,
    targetPageSize = aiPageSize,
    useLlmOverride?: boolean
  ) {
    const useLlm = useLlmOverride ?? aiUseLlm;
    // Cancel any previous in-flight page scan so pagination never gets stuck
    if (aiAbortRef.current) {
      aiAbortRef.current.abort();
    }
    const controller = new AbortController();
    aiAbortRef.current = controller;
    const reqId = ++aiReqIdRef.current;

    setShowAiModal(true);
    setAiLoading(true);
    setAiPage(targetPage);
    setAiCatOverrides({});

    let timedOut = false;
    const timer = useLlm
      ? window.setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, 25000)
      : undefined;

    try {
      const res = await api.aiCategorizeSuggestions(
        targetPageSize,
        useLlm,
        targetPage,
        controller.signal
      );
      if (reqId !== aiReqIdRef.current) return;
      setAiSuggestions(res.suggestions || []);
      setAiPage(res.page || targetPage);
      setAiTotalPages(res.total_pages || 1);
      setAiMeta({
        ollama_used: Boolean(res.ollama_used),
        ollama_model: res.ollama_model || "",
        ollama_error: res.ollama_error || null,
        total_uncategorized_merchants: res.total_uncategorized_merchants || 0,
        total_uncategorized_transactions: res.total_uncategorized_transactions || 0,
      });
    } catch (err) {
      if (reqId !== aiReqIdRef.current) return;
      if (err instanceof Error && err.name === "AbortError") {
        if (timedOut) {
          // Automatically fall back to fast local-only mode so rows always appear
          await fetchAiPage(targetPage, targetPageSize, false);
          setAiMeta((prev) =>
            prev
              ? {
                  ...prev,
                  ollama_error:
                    "Local Ollama took too long — loaded fast history & keyword matches instead.",
                }
              : prev
          );
        }
        return;
      }
      setAiMeta({
        ollama_used: false,
        ollama_model: "",
        ollama_error: err instanceof Error ? err.message : "Unable to run local AI categorization.",
        total_uncategorized_merchants: 0,
        total_uncategorized_transactions: 0,
      });
    } finally {
      if (timer !== undefined) window.clearTimeout(timer);
      if (reqId === aiReqIdRef.current) {
        setAiLoading(false);
      }
    }
  }

  function openAiCategorizer() {
    fetchAiPage(1, aiPageSize, aiUseLlm);
  }

  function getSelectedAiCategory(s: any): string {
    if (Object.prototype.hasOwnProperty.call(aiCatOverrides, s.merchant_name)) {
      return aiCatOverrides[s.merchant_name];
    }
    return s.suggested_category_id || LEAVE_UNCATEGORIZED;
  }

  async function applyAiItems(itemsToApply: any[]) {
    const actionable = itemsToApply
      .map((s) => ({ s, catId: getSelectedAiCategory(s) }))
      .filter((x) => Boolean(x.catId) && x.catId !== LEAVE_UNCATEGORIZED);
    const leftUncatCount = itemsToApply.length - actionable.length;
    if (!actionable.length) {
      setStatusMsg("No categories selected to apply — all selected merchants were left uncategorized.");
      return;
    }
    setAiApplying(true);
    try {
      const payload = actionable.map(({ s, catId }) => ({
        merchant_name: s.merchant_name,
        category_id: catId,
        save_rule: aiSaveRules,
        apply_to_all_matching: false,
      }));
      const res = await api.aiCategorizeApply(payload);
      const appliedNames = new Set(actionable.map(({ s }) => s.merchant_name));
      setAiSuggestions((prev) => prev.filter((s) => !appliedNames.has(s.merchant_name)));
      setAiMeta((prev) =>
        prev
          ? {
              ...prev,
              total_uncategorized_merchants: Math.max(0, prev.total_uncategorized_merchants - res.applied_merchants),
              total_uncategorized_transactions: Math.max(0, prev.total_uncategorized_transactions - res.updated_transactions),
            }
          : prev
      );
      setStatusMsg(
        `Auto-categorized ${res.updated_transactions} transaction(s) across ${res.applied_merchants} merchant(s)${
          res.rules_saved > 0 ? ` and saved ${res.rules_saved} rule(s)` : ""
        }${leftUncatCount > 0 ? ` (${leftUncatCount} left uncategorized)` : ""}.`
      );
      loadTxs();
    } finally {
      setAiApplying(false);
    }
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

          <button
            onClick={openAiCategorizer}
            className="vf-btn-secondary text-xs py-2"
            title="Auto-categorize uncategorized merchants using learned history & local Ollama AI (100% offline)"
          >
            <Sparkles className="w-3.5 h-3.5" /> AI Categorize
          </button>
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

        {learnPrompt && (
          <div
            className="text-xs px-3.5 py-2.5 rounded-xl flex flex-wrap items-center justify-between gap-2.5 border"
            style={{
              backgroundColor: "var(--vf-brand-soft)",
              borderColor: "var(--vf-brand)",
              color: "var(--vf-ink)",
            }}
          >
            <div className="flex items-center gap-2">
              <Sparkles className="w-3.5 h-3.5 shrink-0" style={{ color: "var(--vf-brand)" }} />
              <span>
                Updated <strong>{learnPrompt.merchant_name}</strong> → <strong>{learnPrompt.category_label}</strong>.{" "}
                {learnPrompt.other_count > 0
                  ? `Apply to ${learnPrompt.other_count} other matching transaction(s) and save a rule for future imports?`
                  : "Save a rule so future imports auto-categorize this merchant?"}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {learnPrompt.other_count > 0 ? (
                <>
                  <button
                    type="button"
                    disabled={learningBusy}
                    onClick={() => handleLearnMerchant(true, true)}
                    className="vf-btn-primary text-[11px] py-1 px-2.5"
                  >
                    Apply to All &amp; Remember
                  </button>
                  <button
                    type="button"
                    disabled={learningBusy}
                    onClick={() => handleLearnMerchant(false, true)}
                    className="vf-btn-secondary text-[11px] py-1 px-2.5"
                  >
                    Save Rule Only
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  disabled={learningBusy}
                  onClick={() => handleLearnMerchant(false, true)}
                  className="vf-btn-primary text-[11px] py-1 px-2.5"
                >
                  Remember for Future
                </button>
              )}
              <button
                type="button"
                onClick={() => setLearnPrompt(null)}
                className="p-1 rounded hover:opacity-75 cursor-pointer"
                title="Dismiss"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}

        {statusMsg && (
          <div className="text-xs px-3 py-2 rounded-lg flex items-center justify-between gap-2" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
            <span>{statusMsg}</span>
            <button type="button" onClick={() => setStatusMsg(null)} className="shrink-0 cursor-pointer">
              <X className="w-3.5 h-3.5" />
            </button>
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
              <SortableTh label="Date" sortKey="posted_date" sort={txSort.sort} onToggle={txSort.toggleSort} />
              <SortableTh label="Merchant" sortKey="merchant_name" sort={txSort.sort} onToggle={txSort.toggleSort} />
              <SortableTh label="Account" sortKey="account_name" sort={txSort.sort} onToggle={txSort.toggleSort} />
              <SortableTh label="Category" sortKey="category_name" sort={txSort.sort} onToggle={txSort.toggleSort} />
              <SortableTh label="Amount" sortKey="amount" sort={txSort.sort} onToggle={txSort.toggleSort} align="right" />
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {txSort.sorted.map((tx: any) => (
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
                    onChange={(e) => handleInlineCategory(tx, e.target.value)}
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

      {/* Local AI Auto-Categorize Modal */}
      {showAiModal && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-2xl p-6 space-y-4 max-h-[85vh] flex flex-col">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold flex items-center gap-2">
                  <Sparkles className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
                  Auto-Categorize Uncategorized Merchants (100% Local)
                </h3>
                <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
                  Uses your past manual categorizations, local keyword rules, and your local Ollama model — zero internet required.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowAiModal(false)}
                className="p-1 rounded hover:opacity-75 cursor-pointer"
                title="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {aiMeta && (
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className="vf-badge text-[11px]"
                    style={{
                      backgroundColor: aiMeta.ollama_used ? "var(--vf-positive-soft)" : "var(--vf-surface-subtle)",
                      color: aiMeta.ollama_used ? "var(--vf-positive)" : "var(--vf-ink-muted)",
                    }}
                  >
                    {aiMeta.ollama_used
                      ? `Local Ollama (${aiMeta.ollama_model}) active`
                      : "Learned History & Local Keywords"}
                  </span>
                  <span style={{ color: "var(--vf-ink-muted)" }}>
                    {aiMeta.total_uncategorized_merchants} uncategorized merchant(s) ({aiMeta.total_uncategorized_transactions} txn(s))
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-1.5 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={aiUseLlm}
                      onChange={(e) => {
                        const next = e.target.checked;
                        setAiUseLlm(next);
                        fetchAiPage(aiPage, aiPageSize, next);
                      }}
                    />
                    Use Local AI (Ollama)
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={aiSaveRules}
                      onChange={(e) => setAiSaveRules(e.target.checked)}
                    />
                    Remember as Rules
                  </label>
                </div>
              </div>
            )}

            {aiMeta?.ollama_error && (
              <div
                className="text-xs px-3 py-2 rounded-lg"
                style={{ backgroundColor: "var(--vf-warning-soft)", color: "var(--vf-warning)" }}
              >
                {aiMeta.ollama_error}
              </div>
            )}

            <div className="flex-1 overflow-y-auto space-y-2.5 pr-1">
              {aiLoading && (
                <div className="py-10 text-center text-xs space-y-3" style={{ color: "var(--vf-ink-muted)" }}>
                  <p>
                    {aiUseLlm
                      ? `Scanning page ${aiPage} with learned history & local Ollama AI...`
                      : `Loading page ${aiPage} with learned history & local keywords...`}
                  </p>
                  {aiUseLlm && (
                    <button
                      type="button"
                      onClick={() => {
                        setAiUseLlm(false);
                        fetchAiPage(aiPage, aiPageSize, false);
                      }}
                      className="vf-btn-secondary text-xs py-1 px-3"
                    >
                      Skip Ollama &amp; load instantly
                    </button>
                  )}
                </div>
              )}

              {!aiLoading && aiSuggestions.length === 0 && (
                <div className="py-10 text-center text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                  No category suggestions waiting on this page.
                </div>
              )}

              {!aiLoading &&
                aiSuggestions.map((s) => {
                  const badge =
                    s.source === "history"
                      ? { label: "Learned", bg: "var(--vf-positive-soft)", color: "var(--vf-positive)" }
                      : s.source === "ollama"
                      ? { label: "Local AI", bg: "var(--vf-brand-soft)", color: "var(--vf-brand)" }
                      : s.source === "heuristic"
                      ? { label: "Keyword", bg: "var(--vf-surface-subtle)", color: "var(--vf-ink-muted)" }
                      : { label: "Manual", bg: "var(--vf-warning-soft)", color: "var(--vf-warning)" };
                  const chosenCat = getSelectedAiCategory(s);
                  const isUncat = !chosenCat || chosenCat === LEAVE_UNCATEGORIZED;
                  return (
                    <div
                      key={s.merchant_name}
                      className="vf-card-subtle p-3.5 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                      style={{ opacity: isUncat ? 0.78 : 1 }}
                    >
                      <div className="min-w-0 space-y-0.5 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold truncate">{s.merchant_name}</span>
                          <span
                            className="vf-badge text-[10px]"
                            style={{ backgroundColor: badge.bg, color: badge.color }}
                          >
                            {badge.label}
                          </span>
                          {s.matching_count > 1 && (
                            <span className="text-[10px] tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                              {s.matching_count} txns
                            </span>
                          )}
                          {s.confidence === "low" && (
                            <span className="text-[10px]" style={{ color: "var(--vf-warning)" }}>
                              Review (low confidence)
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] truncate" style={{ color: "var(--vf-ink-muted)" }}>
                          {s.reason} · Sample: {formatMoney(s.sample_amount, s.currency)}
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <select
                          className="vf-input text-xs py-1 px-2 max-w-[190px]"
                          value={chosenCat}
                          onChange={(e) =>
                            setAiCatOverrides((prev) => ({ ...prev, [s.merchant_name]: e.target.value }))
                          }
                        >
                          <option value={LEAVE_UNCATEGORIZED}>— Leave uncategorized —</option>
                          {sortedCategories.map((c) => (
                            <option key={c.id} value={c.id}>
                              {formatCategoryLabel(c)}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          disabled={aiApplying || isUncat}
                          onClick={() => applyAiItems([s])}
                          className="vf-btn-primary text-xs py-1 px-2.5 disabled:opacity-40"
                          title={isUncat ? "Select a category to approve" : "Approve category"}
                        >
                          <Check className="w-3.5 h-3.5" /> Approve
                        </button>
                        <button
                          type="button"
                          disabled={aiApplying || isUncat}
                          onClick={() =>
                            setAiCatOverrides((prev) => ({
                              ...prev,
                              [s.merchant_name]: LEAVE_UNCATEGORIZED,
                            }))
                          }
                          className="vf-btn-secondary text-xs py-1 px-2 disabled:opacity-40"
                          title="Leave this merchant uncategorized"
                        >
                          {isUncat ? "Left" : "Leave"}
                        </button>
                      </div>
                    </div>
                  );
                })}
            </div>

            {(() => {
              const readyCount = aiSuggestions.filter((s) => {
                const c = getSelectedAiCategory(s);
                return Boolean(c) && c !== LEAVE_UNCATEGORIZED;
              }).length;
              return (
                <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t text-xs" style={{ borderColor: "var(--vf-border)" }}>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => fetchAiPage(Math.max(1, aiPage - 1), aiPageSize, aiUseLlm)}
                      disabled={aiApplying || aiPage <= 1}
                      className="vf-btn-secondary text-xs py-1 px-2 disabled:opacity-40"
                    >
                      <ChevronLeft className="w-3.5 h-3.5" /> Prev
                    </button>
                    <span className="tabular-nums px-1.5" style={{ color: "var(--vf-ink-muted)" }}>
                      Page {aiPage} of {aiTotalPages}
                    </span>
                    <button
                      type="button"
                      onClick={() => fetchAiPage(Math.min(aiTotalPages, aiPage + 1), aiPageSize, aiUseLlm)}
                      disabled={aiApplying || aiPage >= aiTotalPages}
                      className="vf-btn-secondary text-xs py-1 px-2 disabled:opacity-40"
                    >
                      Next <ChevronRight className="w-3.5 h-3.5" />
                    </button>
                    <select
                      aria-label="Merchants per page"
                      className="vf-input text-xs py-1 px-2 ml-1"
                      value={aiPageSize}
                      disabled={aiApplying}
                      onChange={(e) => {
                        const sz = Number(e.target.value);
                        setAiPageSize(sz);
                        fetchAiPage(1, sz, aiUseLlm);
                      }}
                    >
                      {[15, 20, 30, 50].map((sz) => (
                        <option key={sz} value={sz}>
                          {sz} / page
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => fetchAiPage(aiPage, aiPageSize, aiUseLlm)}
                      disabled={aiApplying}
                      className="vf-btn-secondary text-xs"
                    >
                      Re-scan
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (aiAbortRef.current) aiAbortRef.current.abort();
                        setShowAiModal(false);
                      }}
                      className="vf-btn-secondary text-xs"
                    >
                      Close
                    </button>
                    {aiSuggestions.length > 0 && (
                      <button
                        type="button"
                        disabled={aiApplying || aiLoading || readyCount === 0}
                        onClick={() => applyAiItems(aiSuggestions)}
                        className="vf-btn-primary text-xs disabled:opacity-40"
                      >
                        <CheckCheck className="w-3.5 h-3.5" />
                        {aiApplying ? "Applying..." : `Approve Page (${readyCount})`}
                      </button>
                    )}
                  </div>
                </div>
              );
            })()}
          </div>
        </div>
      )}
    </div>
  );
}
