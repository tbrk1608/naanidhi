"use client";

import React, { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Plus, Trash2 } from "lucide-react";
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import { currentMonthKey, formatCategoryLabel, formatMoney, formatMonthLabel, shiftMonthKey } from "@/lib/format";
import { InfoTooltip } from "@/components/InfoTooltip";

interface BudgetsViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
}

export function BudgetsView({ displayCurrency, regionFilter }: BudgetsViewProps) {
  const [month, setMonth] = useState(currentMonthKey());
  const [data, setData] = useState<any>(null);
  const [categories, setCategories] = useState<any[]>([]);
  const [form, setForm] = useState({
    category_id: "",
    limit_amount: "",
    rollover_enabled: false,
  });

  async function load() {
    const [bRes, cats] = await Promise.all([
      api.getBudgets(month, displayCurrency, regionFilter),
      api.listCategories(),
    ]);
    setData(bRes);
    const expenseCats = cats.filter((c) => !["Income", "Transfer"].includes(c.group_name));
    setCategories(expenseCats);
    if (expenseCats.length > 0 && !form.category_id) {
      setForm((f) => ({ ...f, category_id: expenseCats[0].id }));
    }
  }

  useEffect(() => {
    load();
  }, [month, displayCurrency, regionFilter]);

  async function handleSaveBudget(e: React.FormEvent) {
    e.preventDefault();
    if (!form.category_id || !form.limit_amount) return;
    await api.upsertBudget(
      {
        category_id: form.category_id,
        month,
        limit_amount: form.limit_amount,
        currency: displayCurrency,
        rollover_enabled: form.rollover_enabled,
      },
      displayCurrency
    );
    setForm((f) => ({ ...f, limit_amount: "" }));
    load();
  }

  return (
    <div className="space-y-6">
      {/* Month selector & totals */}
      <div className="vf-card p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button onClick={() => setMonth((m) => shiftMonthKey(m, -1))} className="vf-btn-secondary p-2">
            <ChevronLeft className="w-4 h-4" />
          </button>
          <div>
            <h2 className="text-lg font-semibold tracking-tight">{formatMonthLabel(month)}</h2>
            {data && (
              <p className="text-xs tabular-nums flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
                <span>Day {data.day_of_month} of {data.days_in_month} · Target pace {data.pace_expected_pct}%</span>
                <InfoTooltip align="left" text="The percentage of the month that has passed. Staying near or below this keeps you on track." />
              </p>
            )}
          </div>
          <button onClick={() => setMonth((m) => shiftMonthKey(m, 1))} className="vf-btn-secondary p-2">
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>

        {data && (
          <div className="flex items-center gap-6 text-sm tabular-nums">
            <div>
              <div className="text-xs flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
                <span>Budgeted</span>
                <InfoTooltip text="Total spending limit you set across all budgeted categories this month." />
              </div>
              <div className="font-semibold">{formatMoney(data.total_budgeted, displayCurrency)}</div>
            </div>
            <div>
              <div className="text-xs flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
                <span>Spent</span>
                <InfoTooltip text="Total money actually spent in those budgeted categories so far this month." />
              </div>
              <div className="font-semibold">{formatMoney(data.total_spent, displayCurrency)}</div>
            </div>
            <div>
              <div className="text-xs flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
                <span>Remaining</span>
                <InfoTooltip align="right" text="Budgeted minus Spent. Negative means you went over your monthly target." />
              </div>
              <div
                className="font-semibold"
                style={{ color: data.total_remaining >= 0 ? "var(--vf-positive)" : "var(--vf-negative)" }}
              >
                {formatMoney(data.total_remaining, displayCurrency)}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Add / Edit Budget Target */}
      <form onSubmit={handleSaveBudget} className="vf-card p-4 flex flex-wrap items-end gap-3">
        <div className="flex-1 min-w-[200px]">
          <label className="block text-xs font-medium mb-1">Category</label>
          <select
            className="vf-input w-full"
            value={form.category_id}
            onChange={(e) => setForm({ ...form, category_id: e.target.value })}
          >
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {formatCategoryLabel(c, { includeGroup: true })}
              </option>
            ))}
          </select>
        </div>
        <div className="w-40">
          <label className="block text-xs font-medium mb-1">Monthly Target ({displayCurrency})</label>
          <input
            type="number"
            step="0.01"
            min="0"
            className="vf-input w-full tabular-nums"
            placeholder="500.00"
            value={form.limit_amount}
            onChange={(e) => setForm({ ...form, limit_amount: e.target.value })}
            required
          />
        </div>
        <label className="flex items-center gap-2 text-xs pb-2.5 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={form.rollover_enabled}
            onChange={(e) => setForm({ ...form, rollover_enabled: e.target.checked })}
          />
          Rollover unused amount
        </label>
        <button type="submit" className="vf-btn-primary">
          <Plus className="w-4 h-4" /> Set Target
        </button>
      </form>

      {/* Budget Progress Cards */}
      <div className="vf-card divide-y" style={{ borderColor: "var(--vf-border)" }}>
        {data?.items?.map((b: any) => {
          const barColor =
            b.pace_status === "over_budget"
              ? "var(--vf-negative)"
              : b.pace_status === "watch"
              ? "var(--vf-warning)"
              : "var(--vf-brand)";
          const statusLabel =
            b.pace_status === "over_budget" ? "Over Budget" : b.pace_status === "watch" ? "Ahead of Pace" : "On Track";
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
                  <span className="w-3 h-3 rounded-full" style={{ backgroundColor: b.category_color }} />
                  <span className="font-semibold text-sm">{b.category_name}</span>
                  <span className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>{b.category_group}</span>
                  {b.rollover_enabled && (
                    <span className="vf-badge text-[11px]" style={{ backgroundColor: "var(--vf-surface-subtle)", color: "var(--vf-ink-secondary)" }}>
                      Rollover {b.rollover_carry !== 0 ? formatMoney(b.rollover_carry, displayCurrency, { signed: true }) : "On"}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-3">
                  <span className="vf-badge text-[11px]" style={{ backgroundColor: statusBg, color: barColor }}>
                    {statusLabel} ({b.percent_used}%)
                  </span>
                  <div className="text-sm tabular-nums">
                    <span className="font-semibold">{formatMoney(b.spent_amount, displayCurrency)}</span>
                    <span style={{ color: "var(--vf-ink-muted)" }}> / {formatMoney(b.effective_limit, displayCurrency)}</span>
                  </div>
                  {b.budget_id && (
                    <button
                      title="Delete budget"
                      onClick={async () => {
                        await api.deleteBudget(b.budget_id);
                        load();
                      }}
                      className="vf-btn-secondary p-1.5"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              </div>

              <div className="relative h-2.5 rounded-full overflow-hidden" style={{ backgroundColor: "var(--vf-surface-subtle)" }}>
                <div
                  className="h-full rounded-full transition-all"
                  style={{ width: `${Math.min(100, b.percent_used)}%`, backgroundColor: barColor }}
                />
                <div
                  title={`Expected pace (${b.pace_expected_pct}%)`}
                  className="absolute top-0 bottom-0 w-0.5"
                  style={{ left: `${Math.min(99, b.pace_expected_pct)}%`, backgroundColor: "var(--vf-ink)", opacity: 0.4 }}
                />
              </div>

              <div className="flex justify-between text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                <span>
                  Remaining:{" "}
                  <strong style={{ color: b.remaining_amount >= 0 ? "var(--vf-ink-secondary)" : "var(--vf-negative)" }}>
                    {formatMoney(b.remaining_amount, displayCurrency)}
                  </strong>
                </span>
                <span>Base limit: {formatMoney(b.limit_amount, displayCurrency)}</span>
              </div>
            </div>
          );
        })}
        {data?.items?.length === 0 && (
          <div className="p-8 text-center text-sm" style={{ color: "var(--vf-ink-muted)" }}>
            No budgets set for {formatMonthLabel(month)} yet. Add a target above.
          </div>
        )}
      </div>
    </div>
  );
}
