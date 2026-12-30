"use client";

import React, { useEffect, useState } from "react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ArrowDownRight, ArrowUpRight, Lightbulb, Sparkles } from "lucide-react";
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatMoney } from "@/lib/format";
import { InfoTooltip } from "@/components/InfoTooltip";
import { DateRangeControl, DateRangeValue, presetToDates } from "@/components/DateRangeControl";
import { SortableTh, useTableSort } from "@/components/SortableTh";

const YOY_PRESETS = [
  { label: "ALL", months: 0 },
  { label: "YTD", months: new Date().getMonth() + 1 },
];

interface YearOverYearViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
}

function YoYBadge({ pct, invertColors = false }: { pct: number | null | undefined; invertColors?: boolean }) {
  if (pct === null || pct === undefined) return null;
  const isPositive = pct >= 0;
  const isGood = invertColors ? !isPositive : isPositive;
  return (
    <span
      className="inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded-full tabular-nums ml-1.5"
      style={{
        backgroundColor: isGood ? "var(--vf-positive-soft)" : "var(--vf-negative-soft)",
        color: isGood ? "var(--vf-positive)" : "var(--vf-negative)",
      }}
    >
      {isPositive ? <ArrowUpRight className="w-2.5 h-2.5" /> : <ArrowDownRight className="w-2.5 h-2.5" />}
      {pct > 0 ? "+" : ""}
      {pct}%
    </span>
  );
}

export function YearOverYearView({ displayCurrency, regionFilter }: YearOverYearViewProps) {
  const [data, setData] = useState<any>(null);
  const [chartMode, setChartMode] = useState<"cashflow" | "balance">("cashflow");
  const [dateRange, setDateRange] = useState<DateRangeValue>({
    label: "ALL",
    months: 0,
    startDate: "",
    endDate: "",
  });

  useEffect(() => {
    const resolved =
      dateRange.label === "Custom"
        ? { startDate: dateRange.startDate || undefined, endDate: dateRange.endDate || undefined }
        : dateRange.label === "YTD"
        ? presetToDates("YTD", dateRange.months)
        : {};
    api.getYearOverYear(displayCurrency, regionFilter, resolved).then(setData);
  }, [
    displayCurrency,
    regionFilter,
    dateRange.label,
    dateRange.months,
    dateRange.startDate,
    dateRange.endDate,
  ]);

  const rawYears: any[] = data?.years || [];
  const yearSort = useTableSort(
    rawYears,
    {
      year: (y: any) => Number(y.year ?? 0),
      opening_balance: (y: any) => Number(y.opening_balance ?? 0),
      earnings: (y: any) => Number(y.earnings ?? 0),
      expenses: (y: any) => Number(y.expenses ?? 0),
      investments: (y: any) => Number(y.investments ?? 0),
      cash_left: (y: any) => Number(y.cash_left ?? 0),
      closing_balance: (y: any) => Number(y.closing_balance ?? 0),
      savings_rate_pct: (y: any) => (y.savings_rate_pct !== null && y.savings_rate_pct !== undefined ? Number(y.savings_rate_pct) : null),
    },
    { key: "year", dir: "desc" }
  );

  if (!data) {
    return <div className="vf-card p-6 h-64 animate-pulse" />;
  }

  const years: any[] = rawYears;
  const totals = data.totals || {};
  const insights: any[] = data.insights || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
          Showing annual opening balance, earnings, expenses, investments, and closing balance.
        </div>
        <DateRangeControl
          presets={YOY_PRESETS}
          value={dateRange}
          onChange={setDateRange}
          variant="segmented"
        />
      </div>

      {years.length === 0 ? (
        <div className="vf-card p-10 text-center space-y-2">
          <Sparkles className="w-6 h-6 mx-auto" style={{ color: "var(--vf-brand)" }} />
          <h2 className="text-base font-semibold">No Yearly Data in This Range</h2>
          <p className="text-xs max-w-md mx-auto" style={{ color: "var(--vf-ink-muted)" }}>
            Try widening your date range or import bank/investment statements to compare years side by side.
          </p>
        </div>
      ) : (
      <>
      {/* Top Totals Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Total Earnings</span>
            <InfoTooltip align="left" text="All non-transfer income across all years shown (salary, interest, dividends, refunds)." />
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums" style={{ color: "var(--vf-positive)" }}>
            {formatMoney(totals.earnings, displayCurrency)}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            Across {years.length} {years.length === 1 ? "year" : "years"}
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Total Expenses</span>
            <InfoTooltip text="All everyday spending and bills across all years shown, excluding transfers and investments." />
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums" style={{ color: "#c2410c" }}>
            {formatMoney(totals.expenses, displayCurrency)}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            Savings rate: {totals.savings_rate}%
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Total Invested</span>
            <InfoTooltip text="Net money moved into investment accounts or Savings categories across all years shown." />
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums" style={{ color: "var(--vf-brand)" }}>
            {formatMoney(totals.investments, displayCurrency)}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            Cash left: {formatMoney(totals.cash_left, displayCurrency, { signed: true })}
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2 flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
            <span>Overall Balance Change</span>
            <InfoTooltip align="right" text="Latest closing net worth minus earliest opening net worth across the years shown." />
          </div>
          <div
            className="text-2xl font-semibold tracking-tight tabular-nums"
            style={{
              color: (totals.overall_balance_change ?? 0) >= 0 ? "var(--vf-positive)" : "var(--vf-negative)",
            }}
          >
            {formatMoney(totals.overall_balance_change, displayCurrency, { signed: true })}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            {formatMoney(years[0].opening_balance, displayCurrency)} →{" "}
            {formatMoney(years[years.length - 1].closing_balance, displayCurrency)}
          </div>
        </div>
      </div>

      {/* Interactive Year-over-Year Chart */}
      <div className="vf-card p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
          <div>
            <h2 className="text-base font-semibold tracking-tight flex items-center gap-1.5">
              <span>Year-over-Year Comparison</span>
              <InfoTooltip align="left" text="Switch between annual Earnings / Expenses / Investments bars or Opening vs Closing Net Worth balance." />
            </h2>
            <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
              All values shown in {displayCurrency} using your offline FX table.
            </p>
          </div>
          <div
            className="inline-flex rounded-lg p-0.5 text-xs border"
            style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
          >
            {[
              { id: "cashflow", label: "Earnings / Expenses / Invested" },
              { id: "balance", label: "Opening vs Closing Balance" },
            ].map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setChartMode(opt.id as "cashflow" | "balance")}
                className="px-3 py-1.5 rounded-md font-medium transition cursor-pointer"
                style={{
                  backgroundColor: chartMode === opt.id ? "var(--vf-surface)" : "transparent",
                  color: chartMode === opt.id ? "var(--vf-ink)" : "var(--vf-ink-muted)",
                }}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            {chartMode === "cashflow" ? (
              <ComposedChart data={years} margin={{ top: 8, right: 12, left: 4, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--vf-border)" vertical={false} />
                <XAxis
                  dataKey="year"
                  tickFormatter={(y) => {
                    const row = years.find((r) => r.year === y);
                    return row?.is_ytd ? `${y} (YTD)` : String(y);
                  }}
                  tick={{ fontSize: 12, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  yAxisId="left"
                  tickFormatter={(v) => formatMoney(v, displayCurrency, { compact: true })}
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                  width={70}
                />
                <YAxis
                  yAxisId="right"
                  orientation="right"
                  tickFormatter={(v) => formatMoney(v, displayCurrency, { compact: true })}
                  tick={{ fontSize: 11, fill: "var(--vf-ink-muted)" }}
                  axisLine={false}
                  tickLine={false}
                  width={70}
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
                <Bar yAxisId="left" dataKey="earnings" name="Earnings" fill="#059669" radius={[5, 5, 0, 0]} />
                <Bar yAxisId="left" dataKey="expenses" name="Expenses" fill="#c2410c" radius={[5, 5, 0, 0]} />
                <Bar yAxisId="left" dataKey="investments" name="Investments" fill="#0f766e" radius={[5, 5, 0, 0]} />
                <Line
                  yAxisId="right"
                  type="monotone"
                  dataKey="closing_balance"
                  name="Closing Balance"
                  stroke="#2563eb"
                  strokeWidth={2.5}
                  dot={{ r: 4 }}
                />
              </ComposedChart>
            ) : (
              <ComposedChart data={years} margin={{ top: 8, right: 12, left: 4, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--vf-border)" vertical={false} />
                <XAxis
                  dataKey="year"
                  tickFormatter={(y) => {
                    const row = years.find((r) => r.year === y);
                    return row?.is_ytd ? `${y} (YTD)` : String(y);
                  }}
                  tick={{ fontSize: 12, fill: "var(--vf-ink-muted)" }}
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
                  formatter={(val: any, name: any) => [formatMoney(Number(val), displayCurrency), name]}
                  contentStyle={{
                    backgroundColor: "var(--vf-surface)",
                    borderColor: "var(--vf-border)",
                    borderRadius: 10,
                    fontSize: 12,
                  }}
                />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="opening_balance" name="Opening Balance" fill="#64748b" radius={[5, 5, 0, 0]} />
                <Bar dataKey="closing_balance" name="Closing Balance" fill="#0f766e" radius={[5, 5, 0, 0]} />
              </ComposedChart>
            )}
          </ResponsiveContainer>
        </div>
      </div>

      {/* Simple Plain-English Insights */}
      {insights.length > 0 && (
        <div className="vf-card p-6 space-y-3">
          <div className="flex items-center gap-2">
            <Lightbulb className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
            <h2 className="text-base font-semibold tracking-tight">Key Insights</h2>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {insights.map((ins, i) => {
              const borderColor =
                ins.tone === "positive"
                  ? "var(--vf-positive)"
                  : ins.tone === "warning"
                  ? "var(--vf-warning)"
                  : "var(--vf-border)";
              return (
                <div
                  key={i}
                  className="vf-card-subtle p-4 border-l-4"
                  style={{ borderLeftColor: borderColor }}
                >
                  <div className="text-sm font-semibold">{ins.title}</div>
                  <p className="text-xs mt-1 leading-relaxed" style={{ color: "var(--vf-ink-secondary)" }}>
                    {ins.detail}
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Yearly Breakdown Table */}
      <div className="vf-card overflow-x-auto">
        <div className="px-6 py-4 border-b flex items-center justify-between" style={{ borderColor: "var(--vf-border)" }}>
          <h2 className="text-base font-semibold tracking-tight flex items-center gap-1.5">
            <span>Annual Breakdown</span>
            <InfoTooltip align="left" text="Opening Balance uses Dec 31 of the prior year when available (or the earliest snapshot in that year)." />
          </h2>
          <span className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
            Currency: {displayCurrency}
          </span>
        </div>
        <table className="vf-table w-full">
          <thead>
            <tr>
              <SortableTh label="Year" sortKey="year" sort={yearSort.sort} onToggle={yearSort.toggleSort} />
              <SortableTh label="Opening Balance" sortKey="opening_balance" sort={yearSort.sort} onToggle={yearSort.toggleSort} align="right" />
              <SortableTh label="Earnings" sortKey="earnings" sort={yearSort.sort} onToggle={yearSort.toggleSort} align="right" />
              <SortableTh label="Expenses" sortKey="expenses" sort={yearSort.sort} onToggle={yearSort.toggleSort} align="right" />
              <SortableTh label="Investments" sortKey="investments" sort={yearSort.sort} onToggle={yearSort.toggleSort} align="right" />
              <SortableTh label="Cash Left" sortKey="cash_left" sort={yearSort.sort} onToggle={yearSort.toggleSort} align="right" />
              <SortableTh label="Closing Balance" sortKey="closing_balance" sort={yearSort.sort} onToggle={yearSort.toggleSort} align="right" />
              <SortableTh label="Savings Rate" sortKey="savings_rate_pct" sort={yearSort.sort} onToggle={yearSort.toggleSort} align="right" />
            </tr>
          </thead>
          <tbody>
            {yearSort.sorted.map((y) => (
              <tr key={y.year}>
                <td className="font-semibold whitespace-nowrap">
                  {y.year}
                  {y.is_ytd && (
                    <span
                      className="vf-badge text-[10px] ml-2"
                      style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
                    >
                      YTD
                    </span>
                  )}
                </td>
                <td className="text-right tabular-nums whitespace-nowrap">
                  <span>{formatMoney(y.opening_balance, displayCurrency)}</span>
                  {y.opening_source !== "prior_year_end" && (
                    <span className="block text-[10px]" style={{ color: "var(--vf-ink-muted)" }}>
                      earliest snapshot
                    </span>
                  )}
                </td>
                <td className="text-right tabular-nums whitespace-nowrap" style={{ color: "var(--vf-positive)" }}>
                  <span className="font-medium">{formatMoney(y.earnings, displayCurrency)}</span>
                  <YoYBadge pct={y.earnings_yoy_pct} />
                </td>
                <td className="text-right tabular-nums whitespace-nowrap">
                  <span>{formatMoney(y.expenses, displayCurrency)}</span>
                  <YoYBadge pct={y.expenses_yoy_pct} invertColors />
                </td>
                <td className="text-right tabular-nums whitespace-nowrap" style={{ color: "var(--vf-brand)" }}>
                  <span className="font-medium">{formatMoney(y.investments, displayCurrency)}</span>
                  <YoYBadge pct={y.investments_yoy_pct} />
                </td>
                <td
                  className="text-right tabular-nums whitespace-nowrap font-medium"
                  style={{ color: y.cash_left >= 0 ? "var(--vf-positive)" : "var(--vf-negative)" }}
                >
                  {formatMoney(y.cash_left, displayCurrency, { signed: true })}
                </td>
                <td className="text-right tabular-nums whitespace-nowrap font-semibold">
                  <span>{formatMoney(y.closing_balance, displayCurrency)}</span>
                  <YoYBadge pct={y.closing_yoy_pct} />
                </td>
                <td className="text-right tabular-nums whitespace-nowrap font-medium">
                  {y.savings_rate}%
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr style={{ backgroundColor: "var(--vf-surface-subtle)", fontWeight: 600 }}>
              <td className="px-3.5 py-3 text-xs uppercase tracking-wider">Total</td>
              <td className="px-3.5 py-3 text-right tabular-nums text-sm">
                {formatMoney(years[0].opening_balance, displayCurrency)}
              </td>
              <td className="px-3.5 py-3 text-right tabular-nums text-sm" style={{ color: "var(--vf-positive)" }}>
                {formatMoney(totals.earnings, displayCurrency)}
              </td>
              <td className="px-3.5 py-3 text-right tabular-nums text-sm">
                {formatMoney(totals.expenses, displayCurrency)}
              </td>
              <td className="px-3.5 py-3 text-right tabular-nums text-sm" style={{ color: "var(--vf-brand)" }}>
                {formatMoney(totals.investments, displayCurrency)}
              </td>
              <td
                className="px-3.5 py-3 text-right tabular-nums text-sm"
                style={{ color: (totals.cash_left ?? 0) >= 0 ? "var(--vf-positive)" : "var(--vf-negative)" }}
              >
                {formatMoney(totals.cash_left, displayCurrency, { signed: true })}
              </td>
              <td className="px-3.5 py-3 text-right tabular-nums text-sm">
                {formatMoney(years[years.length - 1].closing_balance, displayCurrency)}
              </td>
              <td className="px-3.5 py-3 text-right tabular-nums text-sm">
                {totals.savings_rate}%
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      </>
      )}
    </div>
  );
}
