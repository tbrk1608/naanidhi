"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  ChevronRight,
  Gem,
  Layers,
  Pencil,
  Plus,
  Search,
  Trash2,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { api, CurrencyItem, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatMoney, formatShortDate } from "@/lib/format";
import { InfoTooltip } from "@/components/InfoTooltip";
import { DateRangeControl, DateRangeValue, presetToDates } from "@/components/DateRangeControl";
import { SortableTh, useTableSort } from "@/components/SortableTh";

interface InvestmentsViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
  onNavigate: (tab: string) => void;
  currencies?: CurrencyItem[];
}

const RANGE_OPTIONS = [
  { label: "3M", months: 3 },
  { label: "6M", months: 6 },
  { label: "12M", months: 12 },
  { label: "YTD", months: new Date().getMonth() + 1 },
  { label: "ALL", months: 0 },
];

const MANUAL_ASSET_PRESETS = [
  "Free Cash",
  "Gold",
  "Silver",
  "Land / Plot",
  "Real Estate",
  "Fixed Deposit",
  "Crypto",
  "Other Asset",
];

export function InvestmentsView({
  displayCurrency,
  regionFilter,
  currencies,
}: InvestmentsViewProps) {
  const currencyOptions: Array<{ code: string; symbol: string }> =
    currencies && currencies.length > 0
      ? currencies
      : [
          { code: "USD", symbol: "$" },
          { code: "INR", symbol: "₹" },
        ];
  const [dateRange, setDateRange] = useState<DateRangeValue>({
    label: "6M",
    months: 6,
    startDate: "",
    endDate: "",
  });
  const [selectedAccountId, setSelectedAccountId] = useState<string>("");
  const [data, setData] = useState<any>(null);
  const [institutions, setInstitutions] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [assetError, setAssetError] = useState<string | null>(null);

  const [showAddAsset, setShowAddAsset] = useState(false);
  const [assetForm, setAssetForm] = useState({
    name: "",
    category_label: "Free Cash",
    value: "",
    currency: displayCurrency as string,
    effective_date: new Date().toISOString().slice(0, 10),
  });
  const [editingAsset, setEditingAsset] = useState<{
    id: string;
    name: string;
    currency: string;
    value: string;
    effective_date: string;
  } | null>(null);
  const [confirmDeleteAsset, setConfirmDeleteAsset] = useState<{ id: string; name: string } | null>(null);
  const [valuationAsset, setValuationAsset] = useState<{
    id: string;
    name: string;
    currency: string;
    current_balance: number;
    initial_value: number;
  } | null>(null);
  const [valuationMode, setValuationMode] = useState<"depreciate_amount" | "depreciate_pct" | "set_value">("depreciate_amount");
  const [valuationInput, setValuationInput] = useState("");
  const [valuationDate, setValuationDate] = useState(new Date().toISOString().slice(0, 10));
  const [valuationHistory, setValuationHistory] = useState<any[]>([]);
  const [valuationLoading, setValuationLoading] = useState(false);
  const [valuationSaving, setValuationSaving] = useState(false);
  const [valuationError, setValuationError] = useState<string | null>(null);
  const [groupHoldingsByAccount, setGroupHoldingsByAccount] = useState(true);
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});
  const [holdingSearch, setHoldingSearch] = useState("");
  const [holdingAssetFilter, setHoldingAssetFilter] = useState("");
  const [activitySearch, setActivitySearch] = useState("");
  const [activityCatFilter, setActivityCatFilter] = useState("");

  async function load() {
    setLoading(true);
    try {
      const ytdBounds = dateRange.label === "YTD" ? presetToDates("YTD", dateRange.months) : null;
      const startDate =
        dateRange.label === "Custom"
          ? dateRange.startDate || undefined
          : ytdBounds?.startDate || undefined;
      const endDate =
        dateRange.label === "Custom"
          ? dateRange.endDate || undefined
          : ytdBounds?.endDate || undefined;
      const [res, insts] = await Promise.all([
        api.getInvestments(displayCurrency, regionFilter, dateRange.months, selectedAccountId || undefined, {
          startDate,
          endDate,
        }),
        api.listInstitutions(),
      ]);
      setData(res);
      setInstitutions(insts);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load investments overview.");
    } finally {
      setLoading(false);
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
    selectedAccountId,
  ]);

  async function ensureManualInstitutionId(): Promise<string> {
    const existing = institutions.find(
      (i) => i.name.toLowerCase() === "manual assets" || i.parser_preset === "manual"
    );
    if (existing) return existing.id;
    const created = await api.createInstitution({
      name: "Manual Assets",
      parser_preset: "manual",
      default_currency: assetForm.currency || "USD",
      country: assetForm.currency === "INR" ? "IN" : "US",
      logo_color: "#B45309",
    });
    return created.id;
  }

  async function handleAddManualAsset(e: React.FormEvent) {
    e.preventDefault();
    setAssetError(null);
    try {
      const instId = await ensureManualInstitutionId();
      const trimmed = assetForm.name.trim();
      const finalName = trimmed || assetForm.category_label;
      await api.createAccount(
        {
          institution_id: instId,
          name: finalName,
          type: "asset",
          current_balance: assetForm.value,
          currency: assetForm.currency,
          include_in_net_worth: true,
          effective_date: assetForm.effective_date || new Date().toISOString().slice(0, 10),
        },
        displayCurrency
      );
      setShowAddAsset(false);
      setAssetForm({
        name: "",
        category_label: "Free Cash",
        value: "",
        currency: displayCurrency,
        effective_date: new Date().toISOString().slice(0, 10),
      });
      await load();
    } catch (err) {
      setAssetError(err instanceof Error ? err.message : "Unable to save manual asset.");
    }
  }

  async function handleUpdateManualAsset(e: React.FormEvent) {
    e.preventDefault();
    if (!editingAsset) return;
    setAssetError(null);
    try {
      await api.updateAccount(
        editingAsset.id,
        { name: editingAsset.name.trim() || "Manual Asset", currency: editingAsset.currency },
        displayCurrency
      );
      await api.recordSnapshot(
        editingAsset.id,
        editingAsset.effective_date || new Date().toISOString().slice(0, 10),
        editingAsset.value
      );
      setEditingAsset(null);
      await load();
    } catch (err) {
      setAssetError(err instanceof Error ? err.message : "Unable to update manual asset.");
    }
  }

  async function handleDeleteManualAsset() {
    if (!confirmDeleteAsset) return;
    setAssetError(null);
    try {
      await api.deleteAccount(confirmDeleteAsset.id);
      setConfirmDeleteAsset(null);
      await load();
    } catch (err) {
      setAssetError(err instanceof Error ? err.message : "Unable to delete manual asset.");
      setConfirmDeleteAsset(null);
    }
  }

  async function openValuationModal(asset: any) {
    setValuationAsset({
      id: asset.id,
      name: asset.name,
      currency: asset.currency,
      current_balance: Number(asset.current_balance ?? 0),
      initial_value: Number(asset.initial_value ?? asset.current_balance ?? 0),
    });
    setValuationMode("depreciate_amount");
    setValuationInput("");
    setValuationDate(new Date().toISOString().slice(0, 10));
    setValuationError(null);
    setValuationLoading(true);
    try {
      const snaps = await api.listSnapshots(asset.id);
      setValuationHistory(snaps);
    } catch (err) {
      setValuationHistory([]);
      setValuationError(err instanceof Error ? err.message : "Unable to load valuation history.");
    } finally {
      setValuationLoading(false);
    }
  }

  function computePreviewNewValue(): number | null {
    if (!valuationAsset) return null;
    const raw = parseFloat(valuationInput);
    if (Number.isNaN(raw) || raw < 0) return null;
    const curr = valuationAsset.current_balance;
    if (valuationMode === "depreciate_amount") {
      return Math.max(0, Math.round((curr - raw) * 100) / 100);
    }
    if (valuationMode === "depreciate_pct") {
      return Math.max(0, Math.round(curr * (1 - raw / 100) * 100) / 100);
    }
    return Math.max(0, Math.round(raw * 100) / 100);
  }

  async function handleSaveValuation(e: React.FormEvent) {
    e.preventDefault();
    if (!valuationAsset) return;
    const nextVal = computePreviewNewValue();
    if (nextVal === null) {
      setValuationError("Please enter a valid non-negative number.");
      return;
    }
    setValuationSaving(true);
    setValuationError(null);
    try {
      const delta = nextVal - valuationAsset.current_balance;
      const source =
        valuationMode !== "set_value" || delta < 0
          ? "depreciation"
          : delta > 0
          ? "appreciation"
          : "manual";
      await api.recordSnapshot(valuationAsset.id, valuationDate, nextVal.toFixed(2), source);
      const [snaps] = await Promise.all([api.listSnapshots(valuationAsset.id), load()]);
      setValuationHistory(snaps);
      const latestSnap = snaps.length > 0 ? snaps[snaps.length - 1] : null;
      setValuationAsset((prev) =>
        prev
          ? {
              ...prev,
              current_balance: latestSnap ? Number(latestSnap.balance) : nextVal,
            }
          : null
      );
      setValuationInput("");
    } catch (err) {
      setValuationError(err instanceof Error ? err.message : "Unable to record valuation.");
    } finally {
      setValuationSaving(false);
    }
  }

  async function handleDeleteValuationSnapshot(snapshotId: string) {
    if (!valuationAsset) return;
    setValuationError(null);
    try {
      await api.deleteSnapshot(valuationAsset.id, snapshotId);
      const [snaps] = await Promise.all([api.listSnapshots(valuationAsset.id), load()]);
      setValuationHistory(snaps);
      const latestSnap = snaps.length > 0 ? snaps[snaps.length - 1] : null;
      if (latestSnap) {
        setValuationAsset((prev) => (prev ? { ...prev, current_balance: Number(latestSnap.balance) } : null));
      }
    } catch (err) {
      setValuationError(err instanceof Error ? err.message : "Unable to delete snapshot.");
    }
  }

  const rawManualAssets: any[] = data?.manual_assets || [];
  const rawHoldings: any[] = data?.holdings || [];
  const rawActivity: any[] = data?.recent_activity || [];

  const assetClassOptions = useMemo(() => {
    const set = new Set<string>();
    rawHoldings.forEach((h) => {
      if (h.asset_class) set.add(String(h.asset_class));
    });
    return Array.from(set).sort();
  }, [rawHoldings]);

  const activityCategoryOptions = useMemo(() => {
    const set = new Set<string>();
    rawActivity.forEach((t) => {
      if (t.category_name) set.add(String(t.category_name));
    });
    return Array.from(set).sort();
  }, [rawActivity]);

  const filteredHoldings = useMemo(() => {
    const q = holdingSearch.trim().toLowerCase();
    return rawHoldings.filter((h) => {
      if (holdingAssetFilter && h.asset_class !== holdingAssetFilter) return false;
      if (q) {
        const hay = `${h.symbol || ""} ${h.description || ""} ${h.account_name || ""} ${h.asset_class || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rawHoldings, holdingSearch, holdingAssetFilter]);

  const filteredActivity = useMemo(() => {
    const q = activitySearch.trim().toLowerCase();
    return rawActivity.filter((t) => {
      if (activityCatFilter && t.category_name !== activityCatFilter) return false;
      if (q) {
        const hay = `${t.merchant_name || ""} ${t.account_name || ""} ${t.category_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rawActivity, activitySearch, activityCatFilter]);

  const manualSort = useTableSort(
    rawManualAssets,
    {
      name: (a: any) => a.name || "",
      effective_date: (a: any) => a.effective_date || "",
      currency: (a: any) => a.currency || "",
      change_amount: (a: any) => Number(a.change_amount ?? 0),
      value: (a: any) => Number(a.display_value ?? a.current_balance ?? 0),
    },
    { key: "value", dir: "desc" }
  );

  const holdingsSort = useTableSort(
    filteredHoldings,
    {
      symbol: (h: any) => h.symbol || "",
      description: (h: any) => h.description || "",
      account_name: (h: any) => h.account_name || "",
      quantity: (h: any) => (h.quantity !== null && h.quantity !== undefined ? Number(h.quantity) : null),
      last_price: (h: any) => (h.last_price !== null && h.last_price !== undefined ? Number(h.last_price) : null),
      cost_basis: (h: any) => (h.cost_basis !== null && h.cost_basis !== undefined ? Number(h.cost_basis) : null),
      current_value: (h: any) => Number(h.current_value ?? 0),
      total_gain_loss: (h: any) =>
        h.total_gain_loss !== null && h.total_gain_loss !== undefined ? Number(h.total_gain_loss) : null,
      weight_pct: (h: any) => Number(h.weight_pct ?? 0),
    },
    { key: "current_value", dir: "desc" }
  );

  const activitySort = useTableSort(
    filteredActivity,
    {
      posted_date: (t: any) => t.posted_date || "",
      account_name: (t: any) => t.account_name || "",
      merchant_name: (t: any) => t.merchant_name || "",
      category_name: (t: any) => t.category_name || "",
      display_amount: (t: any) => Number(t.display_amount ?? 0),
    },
    { key: "posted_date", dir: "desc" }
  );

  const groupedHoldings = useMemo(() => {
    const map = new Map<
      string,
      {
        key: string;
        accountName: string;
        items: any[];
        totalValue: number;
        totalCostBasis: number;
        hasCostBasis: boolean;
        totalGainLoss: number;
        hasGainLoss: boolean;
        totalWeight: number;
      }
    >();
    holdingsSort.sorted.forEach((h: any) => {
      const key = String(h.account_id || h.account_name || "unknown");
      const name = String(h.account_name || "Investment Account");
      let grp = map.get(key);
      if (!grp) {
        grp = {
          key,
          accountName: name,
          items: [],
          totalValue: 0,
          totalCostBasis: 0,
          hasCostBasis: false,
          totalGainLoss: 0,
          hasGainLoss: false,
          totalWeight: 0,
        };
        map.set(key, grp);
      }
      grp.items.push(h);
      grp.totalValue += Number(h.current_value ?? 0);
      grp.totalWeight += Number(h.weight_pct ?? 0);
      if (h.cost_basis !== null && h.cost_basis !== undefined) {
        grp.totalCostBasis += Number(h.cost_basis);
        grp.hasCostBasis = true;
      }
      if (h.total_gain_loss !== null && h.total_gain_loss !== undefined) {
        grp.totalGainLoss += Number(h.total_gain_loss);
        grp.hasGainLoss = true;
      }
    });
    return Array.from(map.values()).sort((a, b) => b.totalValue - a.totalValue);
  }, [holdingsSort.sorted]);

  if (loading && !data) {
    return (
      <div className="space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="vf-card p-5 h-28 animate-pulse" />
          ))}
        </div>
        <div className="vf-card p-6 h-72 animate-pulse" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="vf-card p-6 text-sm" style={{ color: "var(--vf-negative)" }}>
        {error || "Unable to load investments overview."}
      </div>
    );
  }

  const periodPos = data.period_change >= 0;
  const glPos = (data.total_unrealized_gain_loss ?? 0) >= 0;
  const mktPos = (data.market_growth ?? 0) >= 0;
  const manualAssets = data.manual_assets || [];
  const manualTotal = data.manual_assets_total ?? 0;

  return (
    <div className="space-y-6">
      {/* Header Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <DateRangeControl
            presets={RANGE_OPTIONS}
            value={dateRange}
            onChange={setDateRange}
            variant="segmented"
          />

          <select
            className="vf-input text-xs py-1.5"
            value={selectedAccountId}
            onChange={(e) => setSelectedAccountId(e.target.value)}
          >
            <option value="">All Investment Accounts ({data.accounts.length})</option>
            {data.accounts.map((acc: any) => (
              <option key={acc.id} value={acc.id}>
                {acc.name} {acc.mask_last4 ? `••••${acc.mask_last4}` : ""}
              </option>
            ))}
          </select>
        </div>

        <button
          onClick={() => {
            setAssetForm((f) => ({ ...f, currency: displayCurrency }));
            setShowAddAsset(true);
          }}
          className="vf-btn-primary text-xs py-1.5 px-3"
        >
          <Plus className="w-3.5 h-3.5" /> Add Manual Asset
        </button>
      </div>

      {/* Top KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Total Portfolio</span>
            <InfoTooltip align="left" text="Combined value of all your investment accounts plus any manual or liquid assets you added." />
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums">
            {formatMoney(data.combined_total ?? data.total_value, displayCurrency)}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            Invested {formatMoney(data.total_value, displayCurrency)} · Manual {formatMoney(manualTotal, displayCurrency)}
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Period Growth ({dateRange.label})</span>
            <InfoTooltip text="How much your investment value changed over this time window, including both contributions and market moves." />
          </div>
          <div
            className="text-2xl font-semibold tracking-tight tabular-nums"
            style={{ color: periodPos ? "var(--vf-positive)" : "var(--vf-negative)" }}
          >
            {formatMoney(data.period_change, displayCurrency, { signed: true })}
          </div>
          <div className="mt-2 flex items-center gap-1.5 text-xs tabular-nums">
            <span
              className="vf-badge"
              style={{
                backgroundColor: periodPos ? "var(--vf-positive-soft)" : "var(--vf-negative-soft)",
                color: periodPos ? "var(--vf-positive)" : "var(--vf-negative)",
              }}
            >
              {periodPos ? <ArrowUpRight className="w-3.5 h-3.5" /> : <ArrowDownRight className="w-3.5 h-3.5" />}
              {data.period_change_pct > 0 ? "+" : ""}
              {data.period_change_pct}%
            </span>
            {data.has_growth_history === false ? (
              <span style={{ color: "var(--vf-ink-muted)" }}>
                Est. market: — (needs 2+ snapshots)
              </span>
            ) : (
              <span style={{ color: mktPos ? "var(--vf-ink-secondary)" : "var(--vf-negative)" }}>
                Est. market: {formatMoney(data.market_growth, displayCurrency, { signed: true })}
              </span>
            )}
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Net Contributions</span>
            <InfoTooltip text="Cash you added into investments minus any cash you withdrew during this period." />
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums" style={{ color: "var(--vf-brand)" }}>
            {formatMoney(data.net_contributions, displayCurrency, { signed: true })}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            Dividends &amp; interest: {formatMoney(data.dividends_interest, displayCurrency)}
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Unrealized Gain / Loss</span>
            <InfoTooltip align="right" text="Paper profit or loss on investments you still hold: current value minus what you originally paid (cost basis)." />
          </div>
          {data.has_cost_basis ? (
            <>
              <div
                className="text-2xl font-semibold tracking-tight tabular-nums"
                style={{ color: glPos ? "var(--vf-positive)" : "var(--vf-negative)" }}
              >
                {formatMoney(data.total_unrealized_gain_loss, displayCurrency, { signed: true })}
              </div>
              <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                Cost basis {formatMoney(data.total_cost_basis, displayCurrency)} (
                {data.total_unrealized_gain_loss_pct > 0 ? "+" : ""}
                {data.total_unrealized_gain_loss_pct}%)
              </div>
            </>
          ) : (
            <>
              <div className="text-2xl font-semibold tracking-tight tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                —
              </div>
              <div className="mt-2 text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                Upload Fidelity Positions CSV for cost basis
              </div>
            </>
          )}
        </div>
      </div>

      {/* Portfolio Growth Chart & Asset Allocation */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="vf-card p-6 lg:col-span-2">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight flex items-center gap-2">
                <TrendingUp className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
                Portfolio Growth
              </h2>
              <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
                Historical balances from Fidelity &amp; investment statement snapshots.
              </p>
            </div>
          </div>

          {data.history.length > 0 ? (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={data.history} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <defs>
                    <linearGradient id="invFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#0f766e" stopOpacity={0.24} />
                      <stop offset="95%" stopColor="#0f766e" stopOpacity={0.01} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--vf-border)" vertical={false} />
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
                    width={72}
                  />
                  <Tooltip
                    formatter={(value: any) => [formatMoney(Number(value), displayCurrency), "Portfolio Value"]}
                    labelFormatter={(l) => formatShortDate(String(l))}
                    contentStyle={{
                      backgroundColor: "var(--vf-surface)",
                      borderColor: "var(--vf-border)",
                      borderRadius: 10,
                      fontSize: 12,
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="total_value"
                    stroke="#0f766e"
                    strokeWidth={2.4}
                    fill="url(#invFill)"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-64 flex flex-col items-center justify-center text-center text-xs gap-2" style={{ color: "var(--vf-ink-muted)" }}>
              <p>No investment snapshots yet.</p>
              <p>Drop a Fidelity Positions CSV into <code>./imports</code> and click <strong>Refresh</strong>, or upload via the Import tab.</p>
            </div>
          )}
        </div>

        {/* Asset Allocation */}
        <div className="vf-card p-6 flex flex-col">
          <div className="mb-4">
            <h2 className="text-base font-semibold tracking-tight flex items-center gap-1.5">
              <span>Asset Allocation</span>
              <InfoTooltip align="right" text="Shows how your portfolio is split across stocks/ETFs, cash, bonds, and manual/liquid assets." />
            </h2>
            <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
              Across latest holdings snapshots
            </p>
          </div>

          {data.allocation.length > 0 ? (
            <div className="space-y-4 flex-1">
              <div className="h-3 w-full rounded-full overflow-hidden flex" style={{ backgroundColor: "var(--vf-surface-subtle)" }}>
                {data.allocation.map((a: any) => (
                  <div
                    key={a.asset_class}
                    title={`${a.asset_class}: ${a.weight_pct}%`}
                    style={{ width: `${a.weight_pct}%`, backgroundColor: a.color }}
                  />
                ))}
              </div>
              <div className="space-y-3">
                {data.allocation.map((a: any) => (
                  <div key={a.asset_class} className="flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: a.color }} />
                      <span className="font-medium truncate">{a.asset_class}</span>
                    </div>
                    <div className="text-right tabular-nums shrink-0">
                      <span className="font-semibold">{formatMoney(a.amount, displayCurrency)}</span>
                      <span className="ml-2" style={{ color: "var(--vf-ink-muted)" }}>
                        {a.weight_pct}%
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex-1 flex items-center justify-center text-xs text-center" style={{ color: "var(--vf-ink-muted)" }}>
              Upload a Fidelity Positions CSV to see your asset class breakdown.
            </div>
          )}
        </div>
      </div>

      {/* Manual & Liquid Assets (Free Cash, Gold, Silver, Land, etc.) */}
      <div className="vf-card p-6">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="text-base font-semibold tracking-tight flex items-center gap-2">
              <Gem className="w-4 h-4" style={{ color: "#B45309" }} />
              Manual &amp; Liquid Assets (Free Cash, Gold, Silver, Land, Real Estate)
            </h2>
            <p className="text-xs mt-0.5 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
              Total: <strong>{formatMoney(manualTotal, displayCurrency)}</strong> · Automatically included in your Portfolio &amp; Net Worth
            </p>
          </div>
          <button
            onClick={() => {
              setAssetForm((f) => ({ ...f, currency: displayCurrency }));
              setShowAddAsset(true);
            }}
            className="vf-btn-secondary text-xs py-1.5 px-3"
          >
            <Plus className="w-3.5 h-3.5" /> Add Asset
          </button>
        </div>

        {assetError && (
          <div
            className="mb-3 p-3 rounded-lg text-xs flex items-center justify-between gap-2"
            style={{ backgroundColor: "var(--vf-negative-soft)", color: "var(--vf-negative)" }}
          >
            <span>{assetError}</span>
            <button onClick={() => setAssetError(null)} className="underline text-[11px] cursor-pointer">
              Dismiss
            </button>
          </div>
        )}

        {manualAssets.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="vf-table w-full text-xs sm:text-sm">
              <thead>
                <tr>
                  <SortableTh label="Asset" sortKey="name" sort={manualSort.sort} onToggle={manualSort.toggleSort} />
                  <SortableTh label="Effective Date" sortKey="effective_date" sort={manualSort.sort} onToggle={manualSort.toggleSort} />
                  <SortableTh label="Currency" sortKey="currency" sort={manualSort.sort} onToggle={manualSort.toggleSort} />
                  <SortableTh label="Depreciation / Gain" sortKey="change_amount" sort={manualSort.sort} onToggle={manualSort.toggleSort} align="right" />
                  <SortableTh label="Value" sortKey="value" sort={manualSort.sort} onToggle={manualSort.toggleSort} align="right" />
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {manualSort.sorted.map((a: any) => {
                  const chg = Number(a.change_amount ?? 0);
                  const chgPct = Number(a.change_pct ?? 0);
                  const hasHistory = Number(a.snapshot_count ?? 0) > 1 || chg !== 0;
                  return (
                    <tr key={a.id}>
                      <td className="font-medium">{a.name}</td>
                      <td className="text-xs tabular-nums whitespace-nowrap" style={{ color: "var(--vf-ink-muted)" }}>
                        {a.effective_date ? formatShortDate(a.effective_date) : "—"}
                      </td>
                      <td className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                        {a.currency}
                      </td>
                      <td
                        className="text-right tabular-nums whitespace-nowrap text-xs"
                        style={{
                          color: !hasHistory
                            ? "var(--vf-ink-muted)"
                            : chg < 0
                            ? "var(--vf-negative)"
                            : chg > 0
                            ? "var(--vf-positive)"
                            : "var(--vf-ink-muted)",
                        }}
                      >
                        {hasHistory ? (
                          <div>
                            <span className="font-medium">
                              {formatMoney(chg, a.currency, { signed: true })}
                            </span>
                            <span className="ml-1 opacity-80">
                              ({chgPct > 0 ? "+" : ""}
                              {chgPct}%)
                            </span>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="text-right tabular-nums font-semibold">
                        <div>{formatMoney(a.current_balance, a.currency)}</div>
                        {a.currency !== displayCurrency && (
                          <div className="text-[11px] font-normal" style={{ color: "var(--vf-ink-muted)" }}>
                            ≈ {formatMoney(a.display_value, displayCurrency)}
                          </div>
                        )}
                      </td>
                      <td className="text-right whitespace-nowrap">
                        <button
                          title="Record depreciation or updated valuation (does not count as spending)"
                          onClick={() => openValuationModal(a)}
                          className="vf-btn-secondary py-1 px-2 text-xs mr-1 inline-flex items-center gap-1"
                        >
                          <TrendingDown className="w-3.5 h-3.5" />
                          <span className="hidden sm:inline">Depreciate</span>
                        </button>
                        <button
                          title="Edit asset"
                          onClick={() =>
                            setEditingAsset({
                              id: a.id,
                              name: a.name,
                              currency: a.currency,
                              value: String(a.current_balance),
                              effective_date: a.latest_snapshot_date || a.effective_date || new Date().toISOString().slice(0, 10),
                            })
                          }
                          className="vf-btn-secondary p-1.5 mr-1"
                        >
                          <Pencil className="w-3.5 h-3.5" />
                        </button>
                        <button
                          title="Delete asset"
                          onClick={() => setConfirmDeleteAsset({ id: a.id, name: a.name })}
                          className="vf-btn-secondary p-1.5"
                          style={{ color: "var(--vf-negative)" }}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs py-4 text-center" style={{ color: "var(--vf-ink-muted)" }}>
            No manual assets added yet. Add free cash, gold, silver, land, fixed deposits, or real estate to track them alongside your investments.
          </p>
        )}
      </div>

      {/* Investment Accounts Strip */}
      {data.accounts.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {data.accounts.map((acc: any) => {
            const isActive = selectedAccountId === acc.id;
            const pos = acc.period_change >= 0;
            return (
              <button
                key={acc.id}
                onClick={() => setSelectedAccountId(isActive ? "" : acc.id)}
                className="vf-card p-4 text-left transition cursor-pointer"
                style={{
                  borderColor: isActive ? "var(--vf-brand)" : "var(--vf-border)",
                  backgroundColor: isActive ? "var(--vf-brand-soft)" : "var(--vf-surface)",
                }}
              >
                <div className="flex items-center justify-between mb-1">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: acc.logo_color }} />
                    <span className="font-semibold text-sm truncate">{acc.name}</span>
                  </div>
                  {acc.mask_last4 && (
                    <span className="text-[11px] tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                      ••••{acc.mask_last4}
                    </span>
                  )}
                </div>
                <div className="text-lg font-semibold tabular-nums mt-1">
                  {formatMoney(acc.current_value, displayCurrency)}
                </div>
                <div className="flex items-center justify-between text-[11px] mt-1.5 tabular-nums">
                  <span style={{ color: pos ? "var(--vf-positive)" : "var(--vf-negative)" }}>
                    {formatMoney(acc.period_change, displayCurrency, { signed: true })} (
                    {acc.period_change_pct > 0 ? "+" : ""}
                    {acc.period_change_pct}%)
                  </span>
                  <span style={{ color: "var(--vf-ink-muted)" }}>
                    {acc.holdings_count} holding(s)
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {/* Holdings Table */}
      <div className="vf-card p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="text-base font-semibold tracking-tight">Holdings</h2>
            <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
              {filteredHoldings.length} position(s) across {groupedHoldings.length} account(s). Click any column header to sort.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search
                className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
                style={{ color: "var(--vf-ink-muted)" }}
              />
              <input
                type="text"
                className="vf-input text-xs py-1.5 w-44 sm:w-52"
                style={{ paddingLeft: "2rem" }}
                placeholder="Filter symbol or name..."
                value={holdingSearch}
                onChange={(e) => setHoldingSearch(e.target.value)}
              />
            </div>
            {assetClassOptions.length > 0 && (
              <select
                className="vf-input text-xs py-1.5"
                value={holdingAssetFilter}
                onChange={(e) => setHoldingAssetFilter(e.target.value)}
              >
                <option value="">All Asset Classes</option>
                {assetClassOptions.map((cls) => (
                  <option key={cls} value={cls}>
                    {cls}
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              onClick={() => setGroupHoldingsByAccount((v) => !v)}
              className={groupHoldingsByAccount ? "vf-btn-primary text-xs py-1.5 px-2.5" : "vf-btn-secondary text-xs py-1.5 px-2.5"}
              title="Toggle grouping holdings by account"
            >
              <Layers className="w-3.5 h-3.5" />
              {groupHoldingsByAccount ? "Grouped by Account" : "Flat List"}
            </button>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="vf-table w-full text-xs sm:text-sm">
            <thead>
              <tr>
                <SortableTh label="Symbol" sortKey="symbol" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} />
                <SortableTh label="Description" sortKey="description" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} />
                {!groupHoldingsByAccount && (
                  <SortableTh label="Account" sortKey="account_name" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} />
                )}
                <SortableTh label="Shares" sortKey="quantity" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} align="right" />
                <SortableTh label="Price" sortKey="last_price" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} align="right" />
                <SortableTh label="Cost Basis" sortKey="cost_basis" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} align="right" />
                <SortableTh label="Value" sortKey="current_value" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} align="right" />
                <SortableTh label="Gain / Loss" sortKey="total_gain_loss" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} align="right" />
                <SortableTh label="Weight" sortKey="weight_pct" sort={holdingsSort.sort} onToggle={holdingsSort.toggleSort} align="right" />
              </tr>
            </thead>
            <tbody>
              {groupHoldingsByAccount
                ? groupedHoldings.map((grp) => {
                    const isCollapsed = Boolean(collapsedGroups[grp.key]);
                    const grpGainPos = grp.totalGainLoss >= 0;
                    const grpGainPct =
                      grp.hasCostBasis && grp.totalCostBasis > 0
                        ? Math.round((grp.totalGainLoss / grp.totalCostBasis) * 10000) / 100
                        : null;
                    return (
                      <React.Fragment key={grp.key}>
                        <tr
                          onClick={() =>
                            setCollapsedGroups((prev) => ({ ...prev, [grp.key]: !prev[grp.key] }))
                          }
                          className="cursor-pointer font-semibold"
                          style={{ backgroundColor: "var(--vf-surface-subtle)" }}
                        >
                          <td colSpan={4} className="py-2.5">
                            <span className="inline-flex items-center gap-1.5 text-xs sm:text-sm">
                              {isCollapsed ? (
                                <ChevronRight className="w-4 h-4 shrink-0" />
                              ) : (
                                <ChevronDown className="w-4 h-4 shrink-0" />
                              )}
                              <span>{grp.accountName}</span>
                              <span
                                className="text-[11px] font-normal ml-1"
                                style={{ color: "var(--vf-ink-muted)" }}
                              >
                                ({grp.items.length} holding{grp.items.length === 1 ? "" : "s"})
                              </span>
                            </span>
                          </td>
                          <td className="text-right tabular-nums text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                            {grp.hasCostBasis ? formatMoney(grp.totalCostBasis, displayCurrency) : "—"}
                          </td>
                          <td className="text-right tabular-nums">
                            {formatMoney(grp.totalValue, displayCurrency)}
                          </td>
                          <td
                            className="text-right tabular-nums whitespace-nowrap text-xs"
                            style={{
                              color: !grp.hasGainLoss
                                ? "var(--vf-ink-muted)"
                                : grpGainPos
                                ? "var(--vf-positive)"
                                : "var(--vf-negative)",
                            }}
                          >
                            {grp.hasGainLoss ? (
                              <>
                                {formatMoney(grp.totalGainLoss, displayCurrency, { signed: true })}
                                {grpGainPct !== null && (
                                  <span className="text-[11px] ml-1">
                                    ({grpGainPct > 0 ? "+" : ""}
                                    {grpGainPct}%)
                                  </span>
                                )}
                              </>
                            ) : (
                              "—"
                            )}
                          </td>
                          <td className="text-right tabular-nums text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                            {Math.round(grp.totalWeight * 10) / 10}%
                          </td>
                        </tr>
                        {!isCollapsed &&
                          grp.items.map((h: any) => {
                            const gainPos = (h.total_gain_loss ?? 0) >= 0;
                            return (
                              <tr key={h.id}>
                                <td className="font-semibold whitespace-nowrap pl-7">{h.symbol}</td>
                                <td className="max-w-[200px] truncate" style={{ color: "var(--vf-ink-secondary)" }}>
                                  {h.description}
                                </td>
                                <td className="text-right tabular-nums">
                                  {h.quantity !== null
                                    ? Number(h.quantity).toLocaleString(undefined, { maximumFractionDigits: 3 })
                                    : "—"}
                                </td>
                                <td className="text-right tabular-nums">
                                  {h.last_price !== null ? formatMoney(h.last_price, h.currency) : "—"}
                                </td>
                                <td className="text-right tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                                  {h.cost_basis !== null ? formatMoney(h.cost_basis, displayCurrency) : "—"}
                                </td>
                                <td className="text-right tabular-nums font-semibold">
                                  {formatMoney(h.current_value, displayCurrency)}
                                </td>
                                <td
                                  className="text-right tabular-nums whitespace-nowrap"
                                  style={{
                                    color:
                                      h.total_gain_loss === null
                                        ? "var(--vf-ink-muted)"
                                        : gainPos
                                        ? "var(--vf-positive)"
                                        : "var(--vf-negative)",
                                  }}
                                >
                                  {h.total_gain_loss !== null ? (
                                    <>
                                      {formatMoney(h.total_gain_loss, displayCurrency, { signed: true })}
                                      {h.total_gain_loss_pct !== null && (
                                        <span className="text-[11px] ml-1">
                                          ({h.total_gain_loss_pct > 0 ? "+" : ""}
                                          {h.total_gain_loss_pct}%)
                                        </span>
                                      )}
                                    </>
                                  ) : (
                                    "—"
                                  )}
                                </td>
                                <td className="text-right tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                                  {h.weight_pct}%
                                </td>
                              </tr>
                            );
                          })}
                      </React.Fragment>
                    );
                  })
                : holdingsSort.sorted.map((h: any) => {
                    const gainPos = (h.total_gain_loss ?? 0) >= 0;
                    return (
                      <tr key={h.id}>
                        <td className="font-semibold whitespace-nowrap">{h.symbol}</td>
                        <td className="max-w-[200px] truncate" style={{ color: "var(--vf-ink-secondary)" }}>
                          {h.description}
                        </td>
                        <td className="text-xs whitespace-nowrap" style={{ color: "var(--vf-ink-muted)" }}>
                          {h.account_name}
                        </td>
                        <td className="text-right tabular-nums">
                          {h.quantity !== null
                            ? Number(h.quantity).toLocaleString(undefined, { maximumFractionDigits: 3 })
                            : "—"}
                        </td>
                        <td className="text-right tabular-nums">
                          {h.last_price !== null ? formatMoney(h.last_price, h.currency) : "—"}
                        </td>
                        <td className="text-right tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                          {h.cost_basis !== null ? formatMoney(h.cost_basis, displayCurrency) : "—"}
                        </td>
                        <td className="text-right tabular-nums font-semibold">
                          {formatMoney(h.current_value, displayCurrency)}
                        </td>
                        <td
                          className="text-right tabular-nums whitespace-nowrap"
                          style={{
                            color:
                              h.total_gain_loss === null
                                ? "var(--vf-ink-muted)"
                                : gainPos
                                ? "var(--vf-positive)"
                                : "var(--vf-negative)",
                          }}
                        >
                          {h.total_gain_loss !== null ? (
                            <>
                              {formatMoney(h.total_gain_loss, displayCurrency, { signed: true })}
                              {h.total_gain_loss_pct !== null && (
                                <span className="text-[11px] ml-1">
                                  ({h.total_gain_loss_pct > 0 ? "+" : ""}
                                  {h.total_gain_loss_pct}%)
                                </span>
                              )}
                            </>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="text-right tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                          {h.weight_pct}%
                        </td>
                      </tr>
                    );
                  })}
              {filteredHoldings.length === 0 && (
                <tr>
                  <td colSpan={groupHoldingsByAccount ? 8 : 9} className="text-center py-8 text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    {rawHoldings.length === 0 ? (
                      <>
                        No individual holdings yet. Drop a Fidelity <strong>Positions CSV</strong> or consolidated PDF into <code>./imports</code> and click <strong>Refresh</strong>.
                      </>
                    ) : (
                      "No holdings match your current filter."
                    )}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Recent Investment Activity */}
      <div className="vf-card p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <h2 className="text-base font-semibold tracking-tight">Recent Contributions &amp; Dividends</h2>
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
                placeholder="Search activity..."
                value={activitySearch}
                onChange={(e) => setActivitySearch(e.target.value)}
              />
            </div>
            {activityCategoryOptions.length > 0 && (
              <select
                className="vf-input text-xs py-1.5"
                value={activityCatFilter}
                onChange={(e) => setActivityCatFilter(e.target.value)}
              >
                <option value="">All Categories</option>
                {activityCategoryOptions.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="vf-table w-full text-xs sm:text-sm">
            <thead>
              <tr>
                <SortableTh label="Date" sortKey="posted_date" sort={activitySort.sort} onToggle={activitySort.toggleSort} />
                <SortableTh label="Account" sortKey="account_name" sort={activitySort.sort} onToggle={activitySort.toggleSort} />
                <SortableTh label="Description" sortKey="merchant_name" sort={activitySort.sort} onToggle={activitySort.toggleSort} />
                <SortableTh label="Category" sortKey="category_name" sort={activitySort.sort} onToggle={activitySort.toggleSort} />
                <SortableTh label="Amount" sortKey="display_amount" sort={activitySort.sort} onToggle={activitySort.toggleSort} align="right" />
              </tr>
            </thead>
            <tbody>
              {activitySort.sorted.map((t: any) => (
                <tr key={t.id}>
                  <td className="tabular-nums whitespace-nowrap">{formatShortDate(t.posted_date)}</td>
                  <td className="text-xs whitespace-nowrap" style={{ color: "var(--vf-ink-muted)" }}>
                    {t.account_name}
                  </td>
                  <td className="font-medium truncate max-w-[260px]">{t.merchant_name}</td>
                  <td className="text-xs" style={{ color: "var(--vf-ink-secondary)" }}>
                    {t.category_name}
                  </td>
                  <td
                    className="text-right tabular-nums font-semibold"
                    style={{ color: t.display_amount >= 0 ? "var(--vf-positive)" : "var(--vf-ink)" }}
                  >
                    {formatMoney(t.display_amount, displayCurrency, { signed: t.display_amount > 0 })}
                  </td>
                </tr>
              ))}
              {filteredActivity.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-center py-6 text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    {rawActivity.length === 0
                      ? "No investment activity recorded in this time window."
                      : "No activity matches your current filter."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Add Manual Asset Modal */}
      {showAddAsset && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-md p-6">
            <h3 className="text-base font-semibold mb-1">Add Manual / Liquid Asset</h3>
            <p className="text-xs mb-4" style={{ color: "var(--vf-ink-muted)" }}>
              Track liquid cash, physical gold/silver, land, fixed deposits, crypto, or real estate.
            </p>
            <form onSubmit={handleAddManualAsset} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium mb-1">Asset Type</label>
                <div className="flex flex-wrap gap-1.5">
                  {MANUAL_ASSET_PRESETS.map((preset) => (
                    <button
                      type="button"
                      key={preset}
                      onClick={() =>
                        setAssetForm((f) => {
                          const isDefaultOrEmpty =
                            !f.name.trim() || MANUAL_ASSET_PRESETS.includes(f.name.trim());
                          return {
                            ...f,
                            category_label: preset,
                            name: isDefaultOrEmpty ? preset : f.name,
                          };
                        })
                      }
                      className={
                        assetForm.category_label === preset
                          ? "vf-btn-primary text-[11px] py-1 px-2.5"
                          : "vf-btn-secondary text-[11px] py-1 px-2.5"
                      }
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Asset Name</label>
                <input
                  className="vf-input w-full"
                  placeholder="e.g. Free Cash (Home Safe), Gold 24K Coins, Hyderabad Plot"
                  value={assetForm.name}
                  onChange={(e) => setAssetForm({ ...assetForm, name: e.target.value })}
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">Current Value</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    className="vf-input w-full tabular-nums"
                    placeholder="0.00"
                    value={assetForm.value}
                    onChange={(e) => setAssetForm({ ...assetForm, value: e.target.value })}
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Currency</label>
                  <select
                    className="vf-input w-full"
                    value={assetForm.currency}
                    onChange={(e) => setAssetForm({ ...assetForm, currency: e.target.value })}
                  >
                    {currencyOptions.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} ({c.symbol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Effective Date</label>
                <input
                  type="date"
                  className="vf-input w-full text-xs"
                  value={assetForm.effective_date}
                  onChange={(e) => setAssetForm({ ...assetForm, effective_date: e.target.value })}
                  required
                />
                <p className="text-[11px] mt-1" style={{ color: "var(--vf-ink-muted)" }}>
                  Included in Net Worth &amp; historical graphs starting on this date.
                </p>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowAddAsset(false)} className="vf-btn-secondary">
                  Cancel
                </button>
                <button type="submit" className="vf-btn-primary">
                  Save Asset
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Manual Asset Modal */}
      {editingAsset && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-sm p-6">
            <h3 className="text-base font-semibold mb-1">Edit Manual Asset</h3>
            <p className="text-xs mb-4" style={{ color: "var(--vf-ink-muted)" }}>
              Updates asset details and records a valuation snapshot on the selected date.
            </p>
            <form onSubmit={handleUpdateManualAsset} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium mb-1">Asset Name</label>
                <input
                  type="text"
                  className="vf-input w-full"
                  value={editingAsset.name}
                  onChange={(e) => setEditingAsset({ ...editingAsset, name: e.target.value })}
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">Current Value</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    className="vf-input w-full tabular-nums"
                    value={editingAsset.value}
                    onChange={(e) => setEditingAsset({ ...editingAsset, value: e.target.value })}
                    autoFocus
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Currency</label>
                  <select
                    className="vf-input w-full"
                    value={editingAsset.currency}
                    onChange={(e) => setEditingAsset({ ...editingAsset, currency: e.target.value })}
                  >
                    {currencyOptions.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} ({c.symbol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Effective / Valuation Date</label>
                <input
                  type="date"
                  className="vf-input w-full text-xs"
                  value={editingAsset.effective_date}
                  onChange={(e) => setEditingAsset({ ...editingAsset, effective_date: e.target.value })}
                  required
                />
              </div>
              <div className="flex justify-end gap-2 pt-1">
                <button type="button" onClick={() => setEditingAsset(null)} className="vf-btn-secondary">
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

      {/* Delete Manual Asset Confirmation Modal */}
      {confirmDeleteAsset && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="vf-card w-full max-w-sm p-6">
            <h3 className="text-base font-semibold mb-1">Delete Manual Asset</h3>
            <p className="text-xs mb-5" style={{ color: "var(--vf-ink-muted)" }}>
              Remove <strong>{confirmDeleteAsset.name}</strong> and its valuation history from your portfolio and Net Worth?
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmDeleteAsset(null)}
                className="vf-btn-secondary"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeleteManualAsset}
                className="vf-btn-primary"
                style={{ backgroundColor: "var(--vf-negative)" }}
              >
                <Trash2 className="w-3.5 h-3.5" /> Delete Asset
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Depreciation & Valuation History Modal */}
      {valuationAsset && (() => {
        const previewVal = computePreviewNewValue();
        const previewDelta =
          previewVal !== null ? Math.round((previewVal - valuationAsset.current_balance) * 100) / 100 : null;
        return (
          <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
            <div className="vf-card w-full max-w-xl p-6 max-h-[90vh] overflow-y-auto space-y-5">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="text-base font-semibold flex items-center gap-2">
                    <TrendingDown className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
                    Depreciation &amp; Valuation — {valuationAsset.name}
                  </h3>
                  <p className="text-xs mt-1" style={{ color: "var(--vf-ink-muted)" }}>
                    Recorded as a valuation snapshot — updates Net Worth and asset history without counting as spending in Cash Flow or Budgets.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setValuationAsset(null)}
                  className="vf-btn-secondary text-xs py-1 px-2.5"
                >
                  Close
                </button>
              </div>

              <div
                className="grid grid-cols-2 gap-3 p-3 rounded-lg text-xs"
                style={{ backgroundColor: "var(--vf-surface-subtle)" }}
              >
                <div>
                  <div style={{ color: "var(--vf-ink-muted)" }}>Current Value</div>
                  <div className="text-base font-semibold tabular-nums mt-0.5">
                    {formatMoney(valuationAsset.current_balance, valuationAsset.currency)}
                  </div>
                </div>
                <div>
                  <div style={{ color: "var(--vf-ink-muted)" }}>Initial Value</div>
                  <div className="text-base font-semibold tabular-nums mt-0.5">
                    {formatMoney(valuationAsset.initial_value, valuationAsset.currency)}
                  </div>
                </div>
              </div>

              {valuationError && (
                <div
                  className="p-2.5 rounded-lg text-xs"
                  style={{ backgroundColor: "var(--vf-negative-soft)", color: "var(--vf-negative)" }}
                >
                  {valuationError}
                </div>
              )}

              <form onSubmit={handleSaveValuation} className="space-y-3.5">
                <div>
                  <label className="block text-xs font-medium mb-1.5">Adjustment Method</label>
                  <div className="grid grid-cols-3 gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setValuationMode("depreciate_amount");
                        setValuationInput("");
                      }}
                      className={
                        valuationMode === "depreciate_amount"
                          ? "vf-btn-primary text-xs py-1.5 justify-center"
                          : "vf-btn-secondary text-xs py-1.5 justify-center"
                      }
                    >
                      Depreciate by {valuationAsset.currency}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setValuationMode("depreciate_pct");
                        setValuationInput("");
                      }}
                      className={
                        valuationMode === "depreciate_pct"
                          ? "vf-btn-primary text-xs py-1.5 justify-center"
                          : "vf-btn-secondary text-xs py-1.5 justify-center"
                      }
                    >
                      Depreciate by %
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setValuationMode("set_value");
                        setValuationInput(String(valuationAsset.current_balance));
                      }}
                      className={
                        valuationMode === "set_value"
                          ? "vf-btn-primary text-xs py-1.5 justify-center"
                          : "vf-btn-secondary text-xs py-1.5 justify-center"
                      }
                    >
                      Set New Value
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium mb-1">
                      {valuationMode === "depreciate_amount"
                        ? `Depreciation Amount (${valuationAsset.currency})`
                        : valuationMode === "depreciate_pct"
                        ? "Depreciation Percent (%)"
                        : `Updated Valuation (${valuationAsset.currency})`}
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      max={valuationMode === "depreciate_pct" ? "100" : undefined}
                      className="vf-input w-full tabular-nums"
                      placeholder={
                        valuationMode === "depreciate_pct" ? "e.g. 10" : "e.g. 2500.00"
                      }
                      value={valuationInput}
                      onChange={(e) => setValuationInput(e.target.value)}
                      required
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium mb-1">Effective Date</label>
                    <input
                      type="date"
                      className="vf-input w-full text-xs"
                      value={valuationDate}
                      onChange={(e) => setValuationDate(e.target.value)}
                      required
                    />
                  </div>
                </div>

                {previewVal !== null && previewDelta !== null && (
                  <div
                    className="p-3 rounded-lg text-xs flex flex-wrap items-center justify-between gap-2 tabular-nums"
                    style={{ backgroundColor: "var(--vf-surface-subtle)" }}
                  >
                    <span style={{ color: "var(--vf-ink-secondary)" }}>
                      New asset value on <strong>{formatShortDate(valuationDate)}</strong>:
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm">
                        {formatMoney(previewVal, valuationAsset.currency)}
                      </span>
                      <span
                        className="vf-badge text-[11px]"
                        style={{
                          backgroundColor:
                            previewDelta < 0
                              ? "var(--vf-negative-soft)"
                              : previewDelta > 0
                              ? "var(--vf-positive-soft)"
                              : "var(--vf-surface)",
                          color:
                            previewDelta < 0
                              ? "var(--vf-negative)"
                              : previewDelta > 0
                              ? "var(--vf-positive)"
                              : "var(--vf-ink-muted)",
                        }}
                      >
                        {formatMoney(previewDelta, valuationAsset.currency, { signed: true })}
                      </span>
                    </div>
                  </div>
                )}

                <div className="flex justify-end">
                  <button
                    type="submit"
                    disabled={valuationSaving}
                    className="vf-btn-primary text-xs py-2 px-4"
                  >
                    {valuationSaving ? "Recording..." : "Record Valuation Snapshot"}
                  </button>
                </div>
              </form>

              <div className="border-t pt-4" style={{ borderColor: "var(--vf-border)" }}>
                <div className="text-xs font-semibold mb-2.5 flex items-center justify-between">
                  <span>Valuation &amp; Depreciation History ({valuationHistory.length})</span>
                  <span className="font-normal" style={{ color: "var(--vf-ink-muted)" }}>
                    Oldest → Newest
                  </span>
                </div>
                {valuationLoading ? (
                  <p className="text-xs py-4 text-center" style={{ color: "var(--vf-ink-muted)" }}>
                    Loading history...
                  </p>
                ) : valuationHistory.length === 0 ? (
                  <p className="text-xs py-4 text-center" style={{ color: "var(--vf-ink-muted)" }}>
                    No valuation snapshots recorded yet.
                  </p>
                ) : (
                  <div className="overflow-x-auto max-h-56 overflow-y-auto">
                    <table className="vf-table w-full text-xs">
                      <thead>
                        <tr>
                          <th>Date</th>
                          <th>Type</th>
                          <th className="text-right">Value</th>
                          <th className="text-right">Change</th>
                          <th className="text-right">Remove</th>
                        </tr>
                      </thead>
                      <tbody>
                        {valuationHistory.map((snap: any, idx: number) => {
                          const prev = idx > 0 ? Number(valuationHistory[idx - 1].balance) : null;
                          const curr = Number(snap.balance);
                          const delta = prev !== null ? Math.round((curr - prev) * 100) / 100 : null;
                          const badgeLabel =
                            snap.source === "depreciation"
                              ? "Depreciation"
                              : snap.source === "appreciation"
                              ? "Appreciation"
                              : idx === 0
                              ? "Initial"
                              : "Valuation";
                          return (
                            <tr key={snap.id}>
                              <td className="tabular-nums whitespace-nowrap">
                                {formatShortDate(snap.snapshot_date)}
                              </td>
                              <td>
                                <span
                                  className="vf-badge text-[10px]"
                                  style={{
                                    backgroundColor:
                                      snap.source === "depreciation"
                                        ? "var(--vf-negative-soft)"
                                        : snap.source === "appreciation"
                                        ? "var(--vf-positive-soft)"
                                        : "var(--vf-surface-subtle)",
                                    color:
                                      snap.source === "depreciation"
                                        ? "var(--vf-negative)"
                                        : snap.source === "appreciation"
                                        ? "var(--vf-positive)"
                                        : "var(--vf-ink-secondary)",
                                  }}
                                >
                                  {badgeLabel}
                                </span>
                              </td>
                              <td className="text-right tabular-nums font-medium">
                                {formatMoney(curr, snap.currency || valuationAsset.currency)}
                              </td>
                              <td
                                className="text-right tabular-nums"
                                style={{
                                  color:
                                    delta === null || delta === 0
                                      ? "var(--vf-ink-muted)"
                                      : delta < 0
                                      ? "var(--vf-negative)"
                                      : "var(--vf-positive)",
                                }}
                              >
                                {delta !== null
                                  ? formatMoney(delta, snap.currency || valuationAsset.currency, { signed: true })
                                  : "—"}
                              </td>
                              <td className="text-right">
                                {valuationHistory.length > 1 ? (
                                  <button
                                    type="button"
                                    title="Delete this valuation snapshot"
                                    onClick={() => handleDeleteValuationSnapshot(snap.id)}
                                    className="vf-btn-secondary p-1"
                                    style={{ color: "var(--vf-negative)" }}
                                  >
                                    <Trash2 className="w-3 h-3" />
                                  </button>
                                ) : (
                                  <span className="text-[10px]" style={{ color: "var(--vf-ink-muted)" }}>
                                    Base
                                  </span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
