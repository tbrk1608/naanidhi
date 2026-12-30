"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Calendar,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import {
  currentMonthKey,
  formatCategoryLabel,
  formatMoney,
  formatMonthLabel,
  shiftMonthKey,
} from "@/lib/format";
import { InfoTooltip } from "@/components/InfoTooltip";

interface BudgetsViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
}

const MONTH_PILLS = [
  { num: "01", label: "Jan" },
  { num: "02", label: "Feb" },
  { num: "03", label: "Mar" },
  { num: "04", label: "Apr" },
  { num: "05", label: "May" },
  { num: "06", label: "Jun" },
  { num: "07", label: "Jul" },
  { num: "08", label: "Aug" },
  { num: "09", label: "Sep" },
  { num: "10", label: "Oct" },
  { num: "11", label: "Nov" },
  { num: "12", label: "Dec" },
];

export function BudgetsView({ displayCurrency, regionFilter }: BudgetsViewProps) {
  const todayMonth = currentMonthKey();
  const todayYear = Number(todayMonth.slice(0, 4));
  const todayMonthNum = todayMonth.slice(5, 7);

  const [mode, setMode] = useState<"annual" | "monthly">("annual");
  const [year, setYear] = useState<number>(todayYear);
  const [selectedMonth, setSelectedMonth] = useState<string>(todayMonth);
  const [monthlyViewMonth, setMonthlyViewMonth] = useState<string>(todayMonth);

  const [annualData, setAnnualData] = useState<any>(null);
  const [monthlyData, setMonthlyData] = useState<any>(null);
  const [categories, setCategories] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [expandedCats, setExpandedCats] = useState<Record<string, boolean>>({});

  const [annualForm, setAnnualForm] = useState({
    category_id: "",
    limit_amount: "",
  });
  const [monthlyForm, setMonthlyForm] = useState({
    category_id: "",
    limit_amount: "",
    rollover_enabled: false,
  });

  const sortedCategories = useMemo(() => {
    return [...categories].sort((a, b) =>
      formatCategoryLabel(a, { includeGroup: true }).localeCompare(
        formatCategoryLabel(b, { includeGroup: true }),
        undefined,
        { sensitivity: "base" }
      )
    );
  }, [categories]);

  async function load() {
    setLoading(true);
    try {
      const [cats, mainRes] = await Promise.all([
        api.listCategories(),
        mode === "annual"
          ? api.getAnnualBudgets(year, selectedMonth, displayCurrency, regionFilter)
          : api.getBudgets(monthlyViewMonth, displayCurrency, regionFilter),
      ]);
      const expenseCats = cats.filter((c) => !["Income", "Transfer"].includes(c.group_name));
      setCategories(expenseCats);
      if (mode === "annual") {
        setAnnualData(mainRes);
      } else {
        setMonthlyData(mainRes);
      }
      if (expenseCats.length > 0) {
        const firstSorted = [...expenseCats].sort((a, b) =>
          formatCategoryLabel(a, { includeGroup: true }).localeCompare(
            formatCategoryLabel(b, { includeGroup: true }),
            undefined,
            { sensitivity: "base" }
          )
        )[0];
        setAnnualForm((f) => (f.category_id ? f : { ...f, category_id: firstSorted.id }));
        setMonthlyForm((f) => (f.category_id ? f : { ...f, category_id: firstSorted.id }));
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, [mode, year, selectedMonth, monthlyViewMonth, displayCurrency, regionFilter]);

  function handleChangeYear(delta: number) {
    const nextYear = year + delta;
    setYear(nextYear);
    if (nextYear === todayYear) {
      setSelectedMonth(`${nextYear}-${todayMonthNum}`);
    } else if (nextYear < todayYear) {
      setSelectedMonth(`${nextYear}-12`);
    } else {
      setSelectedMonth(`${nextYear}-01`);
    }
  }

  async function handleSaveAnnualBudget(e: React.FormEvent) {
    e.preventDefault();
    if (!annualForm.category_id || !annualForm.limit_amount) return;
    await api.upsertBudget(
      {
        category_id: annualForm.category_id,
        month: String(year),
        limit_amount: annualForm.limit_amount,
        currency: displayCurrency,
        rollover_enabled: false,
      },
      displayCurrency
    );
    setAnnualForm((f) => ({ ...f, limit_amount: "" }));
    await load();
  }

  async function handleSaveMonthlyBudget(e: React.FormEvent) {
    e.preventDefault();
    if (!monthlyForm.category_id || !monthlyForm.limit_amount) return;
    await api.upsertBudget(
      {
        category_id: monthlyForm.category_id,
        month: monthlyViewMonth,
        limit_amount: monthlyForm.limit_amount,
        currency: displayCurrency,
        rollover_enabled: monthlyForm.rollover_enabled,
      },
      displayCurrency
    );
    setMonthlyForm((f) => ({ ...f, limit_amount: "" }));
    await load();
  }

  const parsedAnnualInput = parseFloat(annualForm.limit_amount);
  const monthlyPreview =
    !Number.isNaN(parsedAnnualInput) && parsedAnnualInput > 0 ? parsedAnnualInput / 12 : null;

  const activeMonthLabel = formatMonthLabel(selectedMonth);

  return (
    <div className="space-y-6">
      {/* Header & Mode Switcher */}
      <div className="vf-card p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          {mode === "annual" ? (
            <>
              <button onClick={() => handleChangeYear(-1)} className="vf-btn-secondary p-2">
                <ChevronLeft className="w-4 h-4" />
              </button>
              <div>
                <h2 className="text-lg font-semibold tracking-tight flex items-center gap-2">
                  <Calendar className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
                  {year} Annual Budget
                </h2>
                {annualData && (
                  <p
                    className="text-xs tabular-nums flex items-center gap-1"
                    style={{ color: "var(--vf-ink-muted)" }}
                  >
                    <span>
                      Day {annualData.day_of_year} of {annualData.days_in_year} · Year pace{" "}
                      {annualData.year_pace_pct}%
                    </span>
                    <InfoTooltip
                      align="left"
                      text="Percentage of the year elapsed so far. Staying near or below this percentage keeps your annual spending on track."
                    />
                  </p>
                )}
              </div>
              <button onClick={() => handleChangeYear(1)} className="vf-btn-secondary p-2">
                <ChevronRight className="w-4 h-4" />
              </button>
            </>
          ) : (
            <>
              <button
                onClick={() => setMonthlyViewMonth((m) => shiftMonthKey(m, -1))}
                className="vf-btn-secondary p-2"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <div>
                <h2 className="text-lg font-semibold tracking-tight">
                  {formatMonthLabel(monthlyViewMonth)}
                </h2>
                {monthlyData && (
                  <p
                    className="text-xs tabular-nums flex items-center gap-1"
                    style={{ color: "var(--vf-ink-muted)" }}
                  >
                    <span>
                      Day {monthlyData.day_of_month} of {monthlyData.days_in_month} · Target pace{" "}
                      {monthlyData.pace_expected_pct}%
                    </span>
                    <InfoTooltip
                      align="left"
                      text="Shows your monthly targets — either custom monthly overrides or 1/12 of your annual budget."
                    />
                  </p>
                )}
              </div>
              <button
                onClick={() => setMonthlyViewMonth((m) => shiftMonthKey(m, 1))}
                className="vf-btn-secondary p-2"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </>
          )}
        </div>

        <div
          className="inline-flex rounded-lg p-1 gap-1"
          style={{ backgroundColor: "var(--vf-surface-subtle)" }}
        >
          <button
            type="button"
            onClick={() => setMode("annual")}
            className={
              mode === "annual"
                ? "vf-btn-primary text-xs py-1.5 px-3"
                : "text-xs py-1.5 px-3 rounded-md cursor-pointer"
            }
            style={mode === "annual" ? undefined : { color: "var(--vf-ink-secondary)" }}
          >
            Annual + Monthly Tracking
          </button>
          <button
            type="button"
            onClick={() => {
              setMonthlyViewMonth(selectedMonth);
              setMode("monthly");
            }}
            className={
              mode === "monthly"
                ? "vf-btn-primary text-xs py-1.5 px-3"
                : "text-xs py-1.5 px-3 rounded-md cursor-pointer"
            }
            style={mode === "monthly" ? undefined : { color: "var(--vf-ink-secondary)" }}
          >
            Monthly Overrides
          </button>
        </div>
      </div>

      {mode === "annual" ? (
        <>
          {/* Annual & Selected-Month KPIs */}
          {annualData && (
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
              <div className="vf-card p-5">
                <div
                  className="text-xs font-medium uppercase tracking-wider mb-1.5 flex items-center gap-1"
                  style={{ color: "var(--vf-ink-muted)" }}
                >
                  <span>Annual Budget ({year})</span>
                  <InfoTooltip
                    align="left"
                    text="Sum of your annual category limits for the year (plus any monthly-only budgets)."
                  />
                </div>
                <div className="text-2xl font-semibold tracking-tight tabular-nums">
                  {formatMoney(annualData.total_annual_budget, displayCurrency)}
                </div>
                <div className="mt-1.5 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                  ≈ {formatMoney(annualData.total_annual_budget / 12, displayCurrency)} / mo avg
                </div>
              </div>

              <div className="vf-card p-5">
                <div
                  className="text-xs font-medium uppercase tracking-wider mb-1.5 flex items-center gap-1"
                  style={{ color: "var(--vf-ink-muted)" }}
                >
                  <span>Spent in {year}</span>
                  <InfoTooltip text="Total actual spending across budgeted categories for the year." />
                </div>
                <div className="text-2xl font-semibold tracking-tight tabular-nums">
                  {formatMoney(annualData.total_ytd_spent, displayCurrency)}
                </div>
                <div className="mt-1.5 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                  {annualData.total_annual_pct_used}% of annual budget used
                </div>
              </div>

              <div className="vf-card p-5">
                <div
                  className="text-xs font-medium uppercase tracking-wider mb-1.5 flex items-center gap-1"
                  style={{ color: "var(--vf-ink-muted)" }}
                >
                  <span>Annual Remaining</span>
                  <InfoTooltip text="Annual Budget minus Spent so far this year." />
                </div>
                <div
                  className="text-2xl font-semibold tracking-tight tabular-nums"
                  style={{
                    color:
                      annualData.total_annual_remaining >= 0
                        ? "var(--vf-positive)"
                        : "var(--vf-negative)",
                  }}
                >
                  {formatMoney(annualData.total_annual_remaining, displayCurrency)}
                </div>
                <div className="mt-1.5 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                  Expected pace: {annualData.year_pace_pct}%
                </div>
              </div>

              <div className="vf-card p-5">
                <div
                  className="text-xs font-medium uppercase tracking-wider mb-1.5 flex items-center gap-1"
                  style={{ color: "var(--vf-ink-muted)" }}
                >
                  <span>{activeMonthLabel}</span>
                  <InfoTooltip
                    align="right"
                    text="Actual spending in the selected month compared to your monthly target (Annual / 12, or any monthly override)."
                  />
                </div>
                <div className="text-2xl font-semibold tracking-tight tabular-nums">
                  {formatMoney(annualData.total_month_spent, displayCurrency)}
                </div>
                <div className="mt-1.5 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                  Target {formatMoney(annualData.total_monthly_target, displayCurrency)} ·{" "}
                  <span
                    style={{
                      color:
                        annualData.total_month_remaining >= 0
                          ? "var(--vf-positive)"
                          : "var(--vf-negative)",
                    }}
                  >
                    {formatMoney(annualData.total_month_remaining, displayCurrency, { signed: true })}
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Monthly Tracking Chart + Clickable 12-Month Strip */}
          {annualData && (
            <div className="vf-card p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-base font-semibold tracking-tight">
                    Monthly Tracking ({year})
                  </h3>
                  <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
                    Compare monthly spending against your monthly target (Annual ÷ 12). Click any month to inspect its breakdown below.
                  </p>
                </div>
                <div className="flex flex-wrap gap-1">
                  {MONTH_PILLS.map((mp) => {
                    const mk = `${year}-${mp.num}`;
                    const isSelected = selectedMonth === mk;
                    return (
                      <button
                        key={mk}
                        type="button"
                        onClick={() => setSelectedMonth(mk)}
                        className="px-2.5 py-1 rounded-md text-xs font-medium transition cursor-pointer"
                        style={{
                          backgroundColor: isSelected
                            ? "var(--vf-brand)"
                            : "var(--vf-surface-subtle)",
                          color: isSelected ? "#FFFFFF" : "var(--vf-ink-secondary)",
                        }}
                      >
                        {mp.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="h-60 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={annualData.monthly_series || []}
                    margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
                    onClick={(state: any) => {
                      const clicked = state?.activePayload?.[0]?.payload?.month;
                      if (clicked) setSelectedMonth(clicked);
                    }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--vf-border)" vertical={false} />
                    <XAxis
                      dataKey="label"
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
                        name === "budgeted" ? "Monthly Target" : "Actual Spent",
                      ]}
                      contentStyle={{
                        backgroundColor: "var(--vf-surface)",
                        borderColor: "var(--vf-border)",
                        borderRadius: 10,
                        fontSize: 12,
                        color: "var(--vf-ink)",
                      }}
                      labelStyle={{ color: "var(--vf-ink)", fontWeight: 600 }}
                      itemStyle={{ color: "var(--vf-ink)" }}
                    />
                    <Legend
                      wrapperStyle={{ fontSize: 12 }}
                      formatter={(v) => (v === "budgeted" ? "Monthly Target" : "Actual Spent")}
                    />
                    <Bar
                      dataKey="budgeted"
                      fill="#94A3B8"
                      fillOpacity={0.45}
                      radius={[4, 4, 0, 0]}
                      cursor="pointer"
                    />
                    <Bar dataKey="spent" fill="#0F766E" radius={[4, 4, 0, 0]} cursor="pointer" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {/* Set Annual Budget Form */}
          <form onSubmit={handleSaveAnnualBudget} className="vf-card p-4 flex flex-wrap items-end gap-3">
            <div className="flex-1 min-w-[220px]">
              <label className="block text-xs font-medium mb-1">Category</label>
              <select
                className="vf-input w-full"
                value={annualForm.category_id}
                onChange={(e) => setAnnualForm({ ...annualForm, category_id: e.target.value })}
              >
                {sortedCategories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {formatCategoryLabel(c, { includeGroup: true })}
                  </option>
                ))}
              </select>
            </div>
            <div className="w-48">
              <label className="block text-xs font-medium mb-1">
                Annual Budget for {year} ({displayCurrency})
              </label>
              <input
                type="number"
                step="0.01"
                min="0"
                className="vf-input w-full tabular-nums"
                placeholder="6000.00"
                value={annualForm.limit_amount}
                onChange={(e) => setAnnualForm({ ...annualForm, limit_amount: e.target.value })}
                required
              />
            </div>
            {monthlyPreview !== null && (
              <div
                className="text-xs pb-2.5 tabular-nums font-medium"
                style={{ color: "var(--vf-brand)" }}
              >
                = {formatMoney(monthlyPreview, displayCurrency)} / month
              </div>
            )}
            <button type="submit" className="vf-btn-primary">
              <Plus className="w-4 h-4" /> Set Annual Budget
            </button>
          </form>

          {/* Annual Category Progress Cards with Expandable 12-Month Breakdown */}
          <div className="vf-card divide-y" style={{ borderColor: "var(--vf-border)" }}>
            {annualData?.items?.map((b: any) => {
              const barColor =
                b.annual_pace_status === "over_budget"
                  ? "var(--vf-negative)"
                  : b.annual_pace_status === "watch"
                  ? "var(--vf-warning)"
                  : "var(--vf-brand)";
              const statusLabel =
                b.annual_pace_status === "over_budget"
                  ? "Over Annual"
                  : b.annual_pace_status === "watch"
                  ? "Ahead of Pace"
                  : "On Track";
              const statusBg =
                b.annual_pace_status === "over_budget"
                  ? "var(--vf-negative-soft)"
                  : b.annual_pace_status === "watch"
                  ? "var(--vf-warning-soft)"
                  : "var(--vf-positive-soft)";
              const monthOver = b.month_spent > b.monthly_target && b.monthly_target > 0;
              const isExpanded = Boolean(expandedCats[b.category_id]);

              return (
                <div key={b.category_id} className="p-5 flex flex-col gap-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="w-3 h-3 rounded-full shrink-0"
                        style={{ backgroundColor: b.category_color }}
                      />
                      <span className="font-semibold text-sm">{b.category_name}</span>
                      <span className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                        {b.category_group}
                      </span>
                      <span
                        className="vf-badge text-[10px]"
                        style={{
                          backgroundColor: "var(--vf-surface-subtle)",
                          color: "var(--vf-ink-secondary)",
                        }}
                      >
                        {b.source === "annual"
                          ? `Annual (${formatMoney(b.base_monthly_target, displayCurrency)}/mo)`
                          : "Sum of Monthly"}
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-2.5">
                      <span
                        className="vf-badge text-[11px]"
                        style={{ backgroundColor: statusBg, color: barColor }}
                      >
                        {statusLabel} ({b.annual_pct_used}%)
                      </span>
                      <div className="text-sm tabular-nums">
                        <span className="font-semibold">
                          {formatMoney(b.ytd_spent, displayCurrency)}
                        </span>
                        <span style={{ color: "var(--vf-ink-muted)" }}>
                          {" "}
                          / {formatMoney(b.annual_limit, displayCurrency)}
                        </span>
                      </div>
                      <button
                        type="button"
                        title="Edit annual budget"
                        onClick={() =>
                          setAnnualForm({
                            category_id: b.category_id,
                            limit_amount: String(b.annual_limit),
                          })
                        }
                        className="vf-btn-secondary p-1.5"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                      {b.budget_id && (
                        <button
                          type="button"
                          title="Delete annual budget"
                          onClick={async () => {
                            await api.deleteBudget(b.budget_id);
                            await load();
                          }}
                          className="vf-btn-secondary p-1.5"
                          style={{ color: "var(--vf-negative)" }}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedCats((prev) => ({
                            ...prev,
                            [b.category_id]: !prev[b.category_id],
                          }))
                        }
                        className="vf-btn-secondary py-1 px-2 text-xs inline-flex items-center gap-1"
                      >
                        {isExpanded ? (
                          <>
                            <ChevronUp className="w-3.5 h-3.5" /> Hide 12M
                          </>
                        ) : (
                          <>
                            <ChevronDown className="w-3.5 h-3.5" /> 12M
                          </>
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Annual Progress Bar */}
                  <div
                    className="relative h-2.5 rounded-full overflow-hidden"
                    style={{ backgroundColor: "var(--vf-surface-subtle)" }}
                  >
                    <div
                      className="h-full rounded-full transition-all"
                      style={{
                        width: `${Math.min(100, b.annual_pct_used)}%`,
                        backgroundColor: barColor,
                      }}
                    />
                    <div
                      title={`Expected year pace (${annualData.year_pace_pct}%)`}
                      className="absolute top-0 bottom-0 w-0.5"
                      style={{
                        left: `${Math.min(99, annualData.year_pace_pct)}%`,
                        backgroundColor: "var(--vf-ink)",
                        opacity: 0.45,
                      }}
                    />
                  </div>

                  {/* Annual remaining + Selected Month summary */}
                  <div
                    className="flex flex-wrap items-center justify-between gap-2 text-xs tabular-nums"
                    style={{ color: "var(--vf-ink-muted)" }}
                  >
                    <span>
                      Annual remaining:{" "}
                      <strong
                        style={{
                          color:
                            b.annual_remaining >= 0
                              ? "var(--vf-ink-secondary)"
                              : "var(--vf-negative)",
                        }}
                      >
                        {formatMoney(b.annual_remaining, displayCurrency)}
                      </strong>
                    </span>
                    <span className="flex items-center gap-1.5">
                      <span>{activeMonthLabel}:</span>
                      <strong
                        style={{
                          color: monthOver ? "var(--vf-negative)" : "var(--vf-ink)",
                        }}
                      >
                        {formatMoney(b.month_spent, displayCurrency)}
                      </strong>
                      <span>/ {formatMoney(b.monthly_target, displayCurrency)}</span>
                      <span
                        className="vf-badge text-[10px]"
                        style={{
                          backgroundColor: monthOver
                            ? "var(--vf-negative-soft)"
                            : "var(--vf-surface-subtle)",
                          color: monthOver ? "var(--vf-negative)" : "var(--vf-ink-secondary)",
                        }}
                      >
                        {b.month_pct_used}%
                      </span>
                    </span>
                  </div>

                  {/* Expandable 12-Month Breakdown Grid */}
                  {isExpanded && (
                    <div
                      className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-2 pt-2 border-t"
                      style={{ borderColor: "var(--vf-border)" }}
                    >
                      {b.monthly_breakdown.map((m: any) => {
                        const isSel = m.month === selectedMonth;
                        const over = m.spent > m.target && m.target > 0;
                        return (
                          <button
                            key={m.month}
                            type="button"
                            onClick={() => setSelectedMonth(m.month)}
                            className="p-2.5 rounded-lg text-left transition cursor-pointer border"
                            style={{
                              backgroundColor: isSel
                                ? "var(--vf-brand-soft)"
                                : "var(--vf-surface-subtle)",
                              borderColor: isSel ? "var(--vf-brand)" : "transparent",
                            }}
                          >
                            <div className="flex items-center justify-between text-[11px] font-semibold">
                              <span>{m.label}</span>
                              {m.is_override && (
                                <span
                                  className="text-[9px] uppercase"
                                  style={{ color: "var(--vf-brand)" }}
                                >
                                  Custom
                                </span>
                              )}
                            </div>
                            <div
                              className="text-xs font-semibold tabular-nums mt-1"
                              style={{ color: over ? "var(--vf-negative)" : "var(--vf-ink)" }}
                            >
                              {formatMoney(m.spent, displayCurrency)}
                            </div>
                            <div
                              className="text-[10px] tabular-nums"
                              style={{ color: "var(--vf-ink-muted)" }}
                            >
                              of {formatMoney(m.target, displayCurrency)}
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}

            {!loading && (!annualData?.items || annualData.items.length === 0) && (
              <div className="p-8 text-center text-sm" style={{ color: "var(--vf-ink-muted)" }}>
                No budgets set for {year} yet. Add an annual target above — it automatically splits into monthly targets you can track each month.
              </div>
            )}
          </div>
        </>
      ) : (
        <>
          {/* Monthly Totals Strip */}
          {monthlyData && (
            <div className="vf-card p-5 flex flex-wrap items-center justify-between gap-4">
              <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                Set a custom monthly limit to override 1/12 of your annual budget for{" "}
                <strong>{formatMonthLabel(monthlyViewMonth)}</strong>.
              </div>
              <div className="flex items-center gap-6 text-sm tabular-nums">
                <div>
                  <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    Budgeted
                  </div>
                  <div className="font-semibold">
                    {formatMoney(monthlyData.total_budgeted, displayCurrency)}
                  </div>
                </div>
                <div>
                  <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    Spent
                  </div>
                  <div className="font-semibold">
                    {formatMoney(monthlyData.total_spent, displayCurrency)}
                  </div>
                </div>
                <div>
                  <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    Remaining
                  </div>
                  <div
                    className="font-semibold"
                    style={{
                      color:
                        monthlyData.total_remaining >= 0
                          ? "var(--vf-positive)"
                          : "var(--vf-negative)",
                    }}
                  >
                    {formatMoney(monthlyData.total_remaining, displayCurrency)}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Monthly Override Form */}
          <form onSubmit={handleSaveMonthlyBudget} className="vf-card p-4 flex flex-wrap items-end gap-3">
            <div className="flex-1 min-w-[200px]">
              <label className="block text-xs font-medium mb-1">Category</label>
              <select
                className="vf-input w-full"
                value={monthlyForm.category_id}
                onChange={(e) => setMonthlyForm({ ...monthlyForm, category_id: e.target.value })}
              >
                {sortedCategories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {formatCategoryLabel(c, { includeGroup: true })}
                  </option>
                ))}
              </select>
            </div>
            <div className="w-40">
              <label className="block text-xs font-medium mb-1">
                Monthly Target ({displayCurrency})
              </label>
              <input
                type="number"
                step="0.01"
                min="0"
                className="vf-input w-full tabular-nums"
                placeholder="500.00"
                value={monthlyForm.limit_amount}
                onChange={(e) => setMonthlyForm({ ...monthlyForm, limit_amount: e.target.value })}
                required
              />
            </div>
            <label className="flex items-center gap-2 text-xs pb-2.5 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={monthlyForm.rollover_enabled}
                onChange={(e) =>
                  setMonthlyForm({ ...monthlyForm, rollover_enabled: e.target.checked })
                }
              />
              Rollover unused amount
            </label>
            <button type="submit" className="vf-btn-primary">
              <Plus className="w-4 h-4" /> Set Monthly Override
            </button>
          </form>

          {/* Monthly Budget Progress Cards */}
          <div className="vf-card divide-y" style={{ borderColor: "var(--vf-border)" }}>
            {monthlyData?.items?.map((b: any) => {
              const barColor =
                b.pace_status === "over_budget"
                  ? "var(--vf-negative)"
                  : b.pace_status === "watch"
                  ? "var(--vf-warning)"
                  : "var(--vf-brand)";
              const statusLabel =
                b.pace_status === "over_budget"
                  ? "Over Budget"
                  : b.pace_status === "watch"
                  ? "Ahead of Pace"
                  : "On Track";
              const statusBg =
                b.pace_status === "over_budget"
                  ? "var(--vf-negative-soft)"
                  : b.pace_status === "watch"
                  ? "var(--vf-warning-soft)"
                  : "var(--vf-positive-soft)";
              return (
                <div key={b.category_id} className="p-5 flex flex-col gap-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <span
                        className="w-3 h-3 rounded-full"
                        style={{ backgroundColor: b.category_color }}
                      />
                      <span className="font-semibold text-sm">{b.category_name}</span>
                      <span className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                        {b.category_group}
                      </span>
                      {b.source === "annual" && (
                        <span
                          className="vf-badge text-[10px]"
                          style={{
                            backgroundColor: "var(--vf-brand-soft)",
                            color: "var(--vf-brand)",
                          }}
                        >
                          From Annual ÷ 12
                        </span>
                      )}
                      {b.rollover_enabled && (
                        <span
                          className="vf-badge text-[11px]"
                          style={{
                            backgroundColor: "var(--vf-surface-subtle)",
                            color: "var(--vf-ink-secondary)",
                          }}
                        >
                          Rollover{" "}
                          {b.rollover_carry !== 0
                            ? formatMoney(b.rollover_carry, displayCurrency, { signed: true })
                            : "On"}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-3">
                      <span
                        className="vf-badge text-[11px]"
                        style={{ backgroundColor: statusBg, color: barColor }}
                      >
                        {statusLabel} ({b.percent_used}%)
                      </span>
                      <div className="text-sm tabular-nums">
                        <span className="font-semibold">
                          {formatMoney(b.spent_amount, displayCurrency)}
                        </span>
                        <span style={{ color: "var(--vf-ink-muted)" }}>
                          {" "}
                          / {formatMoney(b.effective_limit, displayCurrency)}
                        </span>
                      </div>
                      {b.budget_id && b.source === "monthly" && (
                        <button
                          title="Delete monthly override"
                          onClick={async () => {
                            await api.deleteBudget(b.budget_id);
                            await load();
                          }}
                          className="vf-btn-secondary p-1.5"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </div>

                  <div
                    className="relative h-2.5 rounded-full overflow-hidden"
                    style={{ backgroundColor: "var(--vf-surface-subtle)" }}
                  >
                    <div
                      className="h-full rounded-full transition-all"
                      style={{ width: `${Math.min(100, b.percent_used)}%`, backgroundColor: barColor }}
                    />
                    <div
                      title={`Expected pace (${b.pace_expected_pct}%)`}
                      className="absolute top-0 bottom-0 w-0.5"
                      style={{
                        left: `${Math.min(99, b.pace_expected_pct)}%`,
                        backgroundColor: "var(--vf-ink)",
                        opacity: 0.4,
                      }}
                    />
                  </div>

                  <div
                    className="flex justify-between text-xs tabular-nums"
                    style={{ color: "var(--vf-ink-muted)" }}
                  >
                    <span>
                      Remaining:{" "}
                      <strong
                        style={{
                          color:
                            b.remaining_amount >= 0
                              ? "var(--vf-ink-secondary)"
                              : "var(--vf-negative)",
                        }}
                      >
                        {formatMoney(b.remaining_amount, displayCurrency)}
                      </strong>
                    </span>
                    <span>
                      {b.source === "annual" && b.annual_limit
                        ? `Annual limit: ${formatMoney(b.annual_limit, displayCurrency)}`
                        : `Base limit: ${formatMoney(b.limit_amount, displayCurrency)}`}
                    </span>
                  </div>
                </div>
              );
            })}
            {!loading && (!monthlyData?.items || monthlyData.items.length === 0) && (
              <div className="p-8 text-center text-sm" style={{ color: "var(--vf-ink-muted)" }}>
                No budgets set for {formatMonthLabel(monthlyViewMonth)} yet.
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
