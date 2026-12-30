"use client";

import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChevronDown, Filter, X } from "lucide-react";
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatCategoryLabel, formatMoney, formatMonthLabel } from "@/lib/format";
import { InfoTooltip } from "@/components/InfoTooltip";
import { DateRangeControl, DateRangeValue, presetToDates } from "@/components/DateRangeControl";

interface CashFlowViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
}

const CASHFLOW_PRESETS = [
  { label: "3M", months: 3 },
  { label: "6M", months: 6 },
  { label: "12M", months: 12 },
  { label: "YTD", months: new Date().getMonth() + 1 },
];

export function CashFlowView({ displayCurrency, regionFilter }: CashFlowViewProps) {
  const [dateRange, setDateRange] = useState<DateRangeValue>({
    label: "6M",
    months: 6,
    startDate: "",
    endDate: "",
  });
  const [targetMonth, setTargetMonth] = useState<string | undefined>(undefined);
  const [data, setData] = useState<any>(null);

  // Filter options & selections
  const [accounts, setAccounts] = useState<any[]>([]);
  const [categories, setCategories] = useState<any[]>([]);
  const [selectedAccountIds, setSelectedAccountIds] = useState<string[]>([]);
  const [selectedCategoryIds, setSelectedCategoryIds] = useState<string[]>([]);
  const [openMenu, setOpenMenu] = useState<"accounts" | "categories" | null>(null);

  // Category plot controls (for selected range or drilled-in month)
  const [plotMetric, setPlotMetric] = useState<"spend" | "income">("spend");
  const [plotType, setPlotType] = useState<"donut" | "bar" | "by_account">("donut");

  useEffect(() => {
    Promise.all([
      api.listAccounts(displayCurrency, regionFilter),
      api.listCategories(),
    ]).then(([accts, cats]) => {
      setAccounts(accts);
      setCategories(cats);
    });
  }, [displayCurrency, regionFilter]);

  useEffect(() => {
    const resolved =
      dateRange.label === "Custom"
        ? { startDate: dateRange.startDate || undefined, endDate: dateRange.endDate || undefined }
        : dateRange.label === "YTD"
        ? presetToDates("YTD", dateRange.months)
        : {};
    api
      .getCashFlow(displayCurrency, regionFilter, dateRange.months, targetMonth, {
        startDate: resolved.startDate,
        endDate: resolved.endDate,
        accountIds: selectedAccountIds,
        categoryIds: selectedCategoryIds,
      })
      .then(setData);
  }, [
    displayCurrency,
    regionFilter,
    dateRange.label,
    dateRange.months,
    dateRange.startDate,
    dateRange.endDate,
    targetMonth,
    selectedAccountIds,
    selectedCategoryIds,
  ]);

  function toggleSelection(list: string[], id: string, setter: (next: string[]) => void) {
    if (list.includes(id)) {
      setter(list.filter((x) => x !== id));
    } else {
      setter([...list, id]);
    }
  }

  if (!data) {
    return <div className="vf-card p-6 h-64 animate-pulse" />;
  }

  const s = data.summary;
  const activeCatRows: any[] =
    plotMetric === "spend" ? data.by_category || [] : data.income_by_category || [];
  const activeAcctCat: { accounts: any[]; categories: { key: string; color: string }[] } =
    plotMetric === "spend"
      ? data.spending_by_account_category || { accounts: [], categories: [] }
      : data.income_by_account_category || { accounts: [], categories: [] };

  const hasFilters = selectedAccountIds.length > 0 || selectedCategoryIds.length > 0;
  const categoryOptions = categories.filter((c) => c.group_name !== "Transfer");

  const rangeLabel =
    dateRange.label === "Custom"
      ? `${data.start_date} to ${data.end_date}`
      : dateRange.label === "YTD"
      ? "YTD"
      : `Last ${dateRange.label}`;
  const scopeLabel = data.active_month ? formatMonthLabel(data.active_month) : rangeLabel;

  return (
    <div className="space-y-6">
      {/* Header KPI strip & Filters */}
      <div className="vf-card p-6">
        <div className="flex flex-wrap items-start justify-between gap-4 mb-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold tracking-tight">
                Cash Flow · {scopeLabel}
              </h2>
              {data.active_month && (
                <button
                  type="button"
                  onClick={() => setTargetMonth(undefined)}
                  className="vf-badge text-[11px] inline-flex items-center gap-1 cursor-pointer hover:opacity-85"
                  style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
                >
                  Showing single month · Back to {rangeLabel}
                  <X className="w-3 h-3" />
                </button>
              )}
            </div>
            <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
              All numbers and plots reflect <strong>{scopeLabel}</strong>. Click any month bar below to drill into a single month.
            </p>
          </div>
          <DateRangeControl
            presets={CASHFLOW_PRESETS}
            value={dateRange}
            onChange={(next) => {
              setDateRange(next);
              setTargetMonth(undefined);
            }}
            variant="buttons"
          />
        </div>

        {/* Account & Category Multi-Select Filter Bar */}
        <div
          className="flex flex-wrap items-center gap-2.5 pb-4 mb-5 border-b text-xs"
          style={{ borderColor: "var(--vf-border)" }}
        >
          <span className="inline-flex items-center gap-1 font-medium" style={{ color: "var(--vf-ink-muted)" }}>
            <Filter className="w-3.5 h-3.5" /> Filters:
          </span>

          {/* Accounts Multi-Select */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setOpenMenu((m) => (m === "accounts" ? null : "accounts"))}
              className="vf-btn-secondary text-xs py-1.5 px-3"
              style={
                selectedAccountIds.length > 0
                  ? { borderColor: "var(--vf-brand)", color: "var(--vf-brand)" }
                  : undefined
              }
            >
              <span>
                {selectedAccountIds.length === 0
                  ? "All Accounts"
                  : `${selectedAccountIds.length} Account${selectedAccountIds.length > 1 ? "s" : ""}`}
              </span>
              <ChevronDown className="w-3.5 h-3.5" />
            </button>
            {openMenu === "accounts" && (
              <div
                className="absolute left-0 top-full mt-1.5 z-40 w-72 rounded-xl border shadow-xl p-3 space-y-2"
                style={{ backgroundColor: "var(--vf-surface)", borderColor: "var(--vf-border)" }}
              >
                <div className="flex items-center justify-between text-[11px] pb-1.5 border-b" style={{ borderColor: "var(--vf-border)" }}>
                  <span className="font-semibold">Filter by Accounts</span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedAccountIds([])}
                      className="cursor-pointer hover:underline"
                      style={{ color: "var(--vf-brand)" }}
                    >
                      All
                    </button>
                    <button type="button" onClick={() => setOpenMenu(null)} className="cursor-pointer">
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
                <div className="max-h-56 overflow-y-auto space-y-1">
                  {accounts.map((a) => (
                    <label
                      key={a.id}
                      className="flex items-center gap-2 px-1.5 py-1 rounded cursor-pointer hover:opacity-90"
                    >
                      <input
                        type="checkbox"
                        checked={selectedAccountIds.includes(a.id)}
                        onChange={() => toggleSelection(selectedAccountIds, a.id, setSelectedAccountIds)}
                      />
                      <span className="truncate flex-1">{a.name}</span>
                      <span className="text-[10px]" style={{ color: "var(--vf-ink-muted)" }}>
                        {a.currency}
                      </span>
                    </label>
                  ))}
                  {accounts.length === 0 && (
                    <div className="text-[11px] py-2" style={{ color: "var(--vf-ink-muted)" }}>
                      No accounts available.
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Categories Multi-Select */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setOpenMenu((m) => (m === "categories" ? null : "categories"))}
              className="vf-btn-secondary text-xs py-1.5 px-3"
              style={
                selectedCategoryIds.length > 0
                  ? { borderColor: "var(--vf-brand)", color: "var(--vf-brand)" }
                  : undefined
              }
            >
              <span>
                {selectedCategoryIds.length === 0
                  ? "All Categories"
                  : `${selectedCategoryIds.length} Categor${selectedCategoryIds.length > 1 ? "ies" : "y"}`}
              </span>
              <ChevronDown className="w-3.5 h-3.5" />
            </button>
            {openMenu === "categories" && (
              <div
                className="absolute left-0 top-full mt-1.5 z-40 w-80 rounded-xl border shadow-xl p-3 space-y-2"
                style={{ backgroundColor: "var(--vf-surface)", borderColor: "var(--vf-border)" }}
              >
                <div className="flex items-center justify-between text-[11px] pb-1.5 border-b" style={{ borderColor: "var(--vf-border)" }}>
                  <span className="font-semibold">Filter by Categories</span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedCategoryIds([])}
                      className="cursor-pointer hover:underline"
                      style={{ color: "var(--vf-brand)" }}
                    >
                      All
                    </button>
                    <button type="button" onClick={() => setOpenMenu(null)} className="cursor-pointer">
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
                <div className="max-h-64 overflow-y-auto space-y-1">
                  <label className="flex items-center gap-2 px-1.5 py-1 rounded cursor-pointer">
                    <input
                      type="checkbox"
                      checked={selectedCategoryIds.includes("uncategorized")}
                      onChange={() =>
                        toggleSelection(selectedCategoryIds, "uncategorized", setSelectedCategoryIds)
                      }
                    />
                    <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: "#94A3B8" }} />
                    <span className="truncate flex-1">Uncategorized</span>
                  </label>
                  {categoryOptions.map((c) => (
                    <label
                      key={c.id}
                      className="flex items-center gap-2 px-1.5 py-1 rounded cursor-pointer"
                    >
                      <input
                        type="checkbox"
                        checked={selectedCategoryIds.includes(c.id)}
                        onChange={() => toggleSelection(selectedCategoryIds, c.id, setSelectedCategoryIds)}
                      />
                      <span
                        className="w-2 h-2 rounded-full shrink-0"
                        style={{ backgroundColor: c.color || "#475569" }}
                      />
                      <span className="truncate flex-1">
                        {formatCategoryLabel(c, { includeGroup: true })}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            )}
          </div>

          {hasFilters && (
            <button
              type="button"
              onClick={() => {
                setSelectedAccountIds([]);
                setSelectedCategoryIds([]);
                setOpenMenu(null);
              }}
              className="text-xs font-medium cursor-pointer inline-flex items-center gap-1 px-2 py-1"
              style={{ color: "var(--vf-brand)" }}
            >
              <X className="w-3 h-3" /> Clear filters
            </button>
          )}
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-4">
          <div className="vf-card-subtle p-4">
            <div className="text-xs flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
              <span>Total Income</span>
              <InfoTooltip align="left" text="All money coming in this month (salary, interest, refunds). Account transfers and credit card payments are excluded." />
            </div>
            <div className="text-xl font-semibold tabular-nums mt-1" style={{ color: "var(--vf-positive)" }}>
              {formatMoney(s.income, displayCurrency)}
            </div>
            <div className="text-[11px] mt-1 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>100% of inflow</div>
          </div>
          <div className="vf-card-subtle p-4">
            <div className="text-xs flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
              <span>Spent</span>
              <InfoTooltip text="Everyday expenses and bills this month, excluding transfers and money moved to investments." />
            </div>
            <div className="text-xl font-semibold tabular-nums mt-1" style={{ color: "#c2410c" }}>
              {formatMoney(s.expenses, displayCurrency)}
            </div>
            <div className="text-[11px] mt-1 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>{s.spent_pct ?? 0}% of income</div>
          </div>
          <div className="vf-card-subtle p-4">
            <div className="text-xs flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
              <span>Invested</span>
              <InfoTooltip text="Money you transferred into investment accounts or spent in Savings categories this month." />
            </div>
            <div className="text-xl font-semibold tabular-nums mt-1" style={{ color: "var(--vf-brand)" }}>
              {formatMoney(s.invested ?? 0, displayCurrency)}
            </div>
            <div className="text-[11px] mt-1 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>{s.invested_pct ?? 0}% of income</div>
          </div>
          <div className="vf-card-subtle p-4">
            <div className="text-xs flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
              <span>Cash Left</span>
              <InfoTooltip align="right" text="This month's leftover money: Income minus Spent minus Invested. Does not include last month's starting bank balance." />
            </div>
            <div
              className="text-xl font-semibold tabular-nums mt-1"
              style={{ color: (s.cash_left ?? s.net_savings) >= 0 ? "var(--vf-positive)" : "var(--vf-negative)" }}
            >
              {formatMoney(s.cash_left ?? s.net_savings, displayCurrency, { signed: true })}
            </div>
            <div className="text-[11px] mt-1 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
              {s.cash_left_pct ?? 0}% left uninvested
            </div>
          </div>
        </div>

        {/* Stacked Allocation Bar for Selected Month */}
        <div className="mb-6">
          <div className="h-3 w-full rounded-full overflow-hidden flex" style={{ backgroundColor: "var(--vf-surface-subtle)" }}>
            {s.income > 0 && (
              <>
                <div
                  title={`Spent: ${formatMoney(s.expenses, displayCurrency)} (${s.spent_pct ?? 0}%)`}
                  style={{ width: `${Math.max(0, Math.min(100, s.spent_pct ?? 0))}%`, backgroundColor: "#c2410c" }}
                />
                <div
                  title={`Invested: ${formatMoney(s.invested ?? 0, displayCurrency)} (${s.invested_pct ?? 0}%)`}
                  style={{ width: `${Math.max(0, Math.min(100, s.invested_pct ?? 0))}%`, backgroundColor: "#0f766e" }}
                />
                {(s.cash_left ?? s.net_savings) > 0 && (
                  <div
                    title={`Cash Left: ${formatMoney(s.cash_left ?? s.net_savings, displayCurrency)} (${s.cash_left_pct ?? 0}%)`}
                    style={{ width: `${Math.max(0, Math.min(100, s.cash_left_pct ?? 0))}%`, backgroundColor: "#059669" }}
                  />
                )}
              </>
            )}
          </div>
          <div className="flex flex-wrap gap-4 mt-2 text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: "#c2410c" }} /> Spent ({s.spent_pct ?? 0}%)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: "#0f766e" }} /> Invested ({s.invested_pct ?? 0}%)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: "#059669" }} /> Cash Left ({s.cash_left_pct ?? 0}%)
            </span>
            <span className="ml-auto tabular-nums inline-flex items-center gap-1">
              <span>Total savings rate (Invested + Cash Left): <strong>{s.savings_rate}%</strong></span>
              <InfoTooltip align="right" position="top" text="Percent of this month's income that you kept—either invested or left as cash." />
            </span>
          </div>
        </div>

        <div className="h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={data.monthly_series}
              onClick={(state) => {
                if (state?.activeLabel) {
                  const clicked = String(state.activeLabel);
                  setTargetMonth((prev) => (prev === clicked ? undefined : clicked));
                }
              }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="var(--vf-border)" vertical={false} />
              <XAxis
                dataKey="month"
                tickFormatter={(m) => formatMonthLabel(m)}
                tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                tickFormatter={(v) => formatMoney(v, displayCurrency, { compact: true })}
                tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                axisLine={false}
                tickLine={false}
                width={68}
              />
              <Tooltip
                formatter={(val: any, name: any) => [formatMoney(Number(val), displayCurrency), name]}
                labelFormatter={(l) => formatMonthLabel(String(l))}
                contentStyle={{
                  backgroundColor: "var(--vf-surface)",
                  borderColor: "var(--vf-border)",
                  borderRadius: 10,
                  fontSize: 12,
                }}
              />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="income" name="Income" fill="#059669" radius={[5, 5, 0, 0]} />
              <Bar dataKey="expenses" name="Spent" fill="#c2410c" radius={[5, 5, 0, 0]} />
              <Bar dataKey="invested" name="Invested" fill="#0f766e" radius={[5, 5, 0, 0]} />
              <Bar dataKey="cash_left" name="Cash Left" fill="#0284c7" radius={[5, 5, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Category & Account Plot Explorer for Selected Range / Month */}
      <div className="vf-card p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold tracking-tight flex items-center gap-1.5">
              <span>
                {plotMetric === "spend" ? "Spending" : "Income"} by Category · {scopeLabel}
              </span>
              <InfoTooltip
                align="left"
                text="Visualize how your selected range (or clicked month) splits across categories—either combined or stacked by individual account."
              />
            </h3>
            <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
              {selectedAccountIds.length === 0
                ? "Across all accounts"
                : `Filtered to ${selectedAccountIds.length} account(s)`}
              {selectedCategoryIds.length > 0 ? ` · ${selectedCategoryIds.length} category filter(s)` : ""}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Spend vs Income switch */}
            <div
              className="inline-flex rounded-lg p-0.5 text-xs border"
              style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
            >
              {[
                { id: "spend", label: "Spending" },
                { id: "income", label: "Income" },
              ].map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setPlotMetric(m.id as "spend" | "income")}
                  className="px-3 py-1.5 rounded-md font-medium transition cursor-pointer"
                  style={{
                    backgroundColor: plotMetric === m.id ? "var(--vf-surface)" : "transparent",
                    color: plotMetric === m.id ? "var(--vf-ink)" : "var(--vf-ink-muted)",
                  }}
                >
                  {m.label}
                </button>
              ))}
            </div>

            {/* Plot Type switch */}
            <div
              className="inline-flex rounded-lg p-0.5 text-xs border"
              style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
            >
              {[
                { id: "donut", label: "Donut" },
                { id: "bar", label: "Category Bars" },
                { id: "by_account", label: "By Account" },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setPlotType(t.id as "donut" | "bar" | "by_account")}
                  className="px-3 py-1.5 rounded-md font-medium transition cursor-pointer"
                  style={{
                    backgroundColor: plotType === t.id ? "var(--vf-surface)" : "transparent",
                    color: plotType === t.id ? "var(--vf-ink)" : "var(--vf-ink-muted)",
                  }}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="h-72 w-full">
          {plotType === "donut" && activeCatRows.length > 0 && (
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={activeCatRows}
                  dataKey="amount"
                  nameKey="name"
                  cx="50%"
                  cy="50%"
                  innerRadius={62}
                  outerRadius={105}
                  paddingAngle={2}
                >
                  {activeCatRows.map((entry: any, idx: number) => (
                    <Cell key={`${entry.name}-${idx}`} fill={entry.color || "#475569"} />
                  ))}
                </Pie>
                <Tooltip
                  formatter={(val: any, name: any) => [formatMoney(Number(val), displayCurrency), name]}
                  contentStyle={{
                    backgroundColor: "var(--vf-surface)",
                    borderColor: "var(--vf-border)",
                    color: "var(--vf-ink)",
                    borderRadius: 10,
                    fontSize: 12,
                  }}
                  itemStyle={{ color: "var(--vf-ink)" }}
                  labelStyle={{ color: "var(--vf-ink)" }}
                />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
          )}

          {plotType === "bar" && activeCatRows.length > 0 && (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={activeCatRows.slice(0, 10)}
                layout="vertical"
                margin={{ top: 4, right: 20, left: 10, bottom: 4 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="var(--vf-border)" horizontal={false} />
                <XAxis
                  type="number"
                  tickFormatter={(v) => formatMoney(v, displayCurrency, { compact: true })}
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  type="category"
                  dataKey="name"
                  width={140}
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  formatter={(val: any) => [formatMoney(Number(val), displayCurrency), plotMetric === "spend" ? "Spent" : "Income"]}
                  contentStyle={{
                    backgroundColor: "var(--vf-surface)",
                    borderColor: "var(--vf-border)",
                    borderRadius: 10,
                    fontSize: 12,
                  }}
                />
                <Bar dataKey="amount" radius={[0, 5, 5, 0]}>
                  {activeCatRows.slice(0, 10).map((entry: any, idx: number) => (
                    <Cell key={`${entry.name}-${idx}`} fill={entry.color || "#475569"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}

          {plotType === "by_account" && activeAcctCat.accounts.length > 0 && (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={activeAcctCat.accounts}
                margin={{ top: 8, right: 16, left: 4, bottom: 8 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="var(--vf-border)" vertical={false} />
                <XAxis
                  dataKey="account_name"
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tickFormatter={(v) => formatMoney(v, displayCurrency, { compact: true })}
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                  width={68}
                />
                <Tooltip
                  formatter={(val: any, name: any) => [formatMoney(Number(val), displayCurrency), name]}
                  contentStyle={{
                    backgroundColor: "var(--vf-surface)",
                    borderColor: "var(--vf-border)",
                    borderRadius: 10,
                    fontSize: 12,
                  }}
                />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                {activeAcctCat.categories.map((cat) => (
                  <Bar
                    key={cat.key}
                    dataKey={cat.key}
                    stackId="acct"
                    fill={cat.color}
                    radius={[3, 3, 0, 0]}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          )}

          {((plotType !== "by_account" && activeCatRows.length === 0) ||
            (plotType === "by_account" && activeAcctCat.accounts.length === 0)) && (
            <div
              className="h-full flex items-center justify-center text-xs"
              style={{ color: "var(--vf-ink-muted)" }}
            >
              No {plotMetric === "spend" ? "spending" : "income"} data for {scopeLabel} with your current filters.
            </div>
          )}
        </div>
      </div>

      {/* Category Breakdown List & Top Merchants */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="vf-card p-6">
          <h3 className="text-base font-semibold mb-4">
            {plotMetric === "spend" ? "Spending" : "Income"} Breakdown ({scopeLabel})
          </h3>
          <div className="space-y-3.5">
            {activeCatRows.map((cat: any) => (
              <div key={cat.name}>
                <div className="flex items-center justify-between text-sm mb-1">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: cat.color }} />
                    <span className="font-medium truncate">{cat.name}</span>
                  </div>
                  <div className="tabular-nums text-xs sm:text-sm shrink-0">
                    <span className="font-semibold">{formatMoney(cat.amount, displayCurrency)}</span>
                    <span className="ml-2" style={{ color: "var(--vf-ink-muted)" }}>
                      {cat.share_pct}%
                    </span>
                  </div>
                </div>
                <div className="h-2 rounded-full overflow-hidden" style={{ backgroundColor: "var(--vf-surface-subtle)" }}>
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${Math.min(100, cat.share_pct)}%`, backgroundColor: cat.color }}
                  />
                </div>
              </div>
            ))}
            {activeCatRows.length === 0 && (
              <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                No {plotMetric === "spend" ? "expenses" : "income"} recorded for {scopeLabel}.
              </p>
            )}
          </div>
        </div>

        <div className="vf-card p-6">
          <h3 className="text-base font-semibold mb-4">
            Top Merchants ({scopeLabel})
          </h3>
          <table className="vf-table w-full">
            <thead>
              <tr>
                <th>Merchant</th>
                <th className="text-right">Txns</th>
                <th className="text-right">Total</th>
              </tr>
            </thead>
            <tbody>
              {data.top_merchants.map((m: any) => {
                const nativeCurr = m.currency || displayCurrency;
                const nativeAmt = m.native_amount ?? m.amount;
                return (
                  <tr key={`${m.merchant_name}-${nativeCurr}`}>
                    <td className="font-medium">{m.merchant_name}</td>
                    <td className="text-right tabular-nums text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                      {m.count}
                    </td>
                    <td className="text-right tabular-nums whitespace-nowrap">
                      <div className="font-semibold">
                        {formatMoney(nativeAmt, nativeCurr)}
                      </div>
                      {nativeCurr !== displayCurrency && (
                        <div className="text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                          ≈ {formatMoney(m.amount, displayCurrency)}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
              {data.top_merchants.length === 0 && (
                <tr>
                  <td colSpan={3} className="text-center py-6 text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    No merchant spend recorded for {scopeLabel}.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
