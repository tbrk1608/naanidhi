"use client";

import React, { useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CalendarClock,
  CheckCircle2,
  Clock,
  Upload,
} from "lucide-react";
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatMoney, formatShortDate } from "@/lib/format";

interface OverviewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
  onNavigate: (tab: string) => void;
}

export function OverviewView({ displayCurrency, regionFilter, onNavigate }: OverviewProps) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .getOverview(displayCurrency, regionFilter)
      .then((res) => {
        if (active) {
          setData(res);
          setError(null);
        }
      })
      .catch((e) => active && setError(e.message))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [displayCurrency, regionFilter]);

  if (loading && !data) {
    return (
      <div className="space-y-4">
        <div className="vf-card p-6 h-40 animate-pulse" />
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="vf-card p-5 h-28 animate-pulse" />
          ))}
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="vf-card p-6 text-sm" style={{ color: "var(--vf-negative)" }}>
        {error || "Unable to load overview."}
      </div>
    );
  }

  const nw = data.net_worth;
  const cf = data.cash_flow.summary;
  const budgets = data.budgets;
  const positiveChange = nw.change_amount >= 0;

  return (
    <div className="space-y-6">
      {/* Top KPI Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2" style={{ color: "var(--vf-ink-muted)" }}>
            Net Worth
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums">
            {formatMoney(nw.net_worth, displayCurrency)}
          </div>
          <div className="mt-2 flex items-center gap-1.5 text-xs tabular-nums">
            <span
              className="vf-badge"
              style={{
                backgroundColor: positiveChange ? "var(--vf-positive-soft)" : "var(--vf-negative-soft)",
                color: positiveChange ? "var(--vf-positive)" : "var(--vf-negative)",
              }}
            >
              {positiveChange ? <ArrowUpRight className="w-3.5 h-3.5" /> : <ArrowDownRight className="w-3.5 h-3.5" />}
              {formatMoney(nw.change_amount, displayCurrency, { signed: true })} ({nw.change_pct > 0 ? "+" : ""}
              {nw.change_pct}%)
            </span>
            <span style={{ color: "var(--vf-ink-muted)" }}>6M</span>
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2" style={{ color: "var(--vf-ink-muted)" }}>
            Income ({cf.month})
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums" style={{ color: "var(--vf-positive)" }}>
            {formatMoney(cf.income, displayCurrency)}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            Excluding transfers &amp; card payments
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2" style={{ color: "var(--vf-ink-muted)" }}>
            Spending ({cf.month})
          </div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums">
            {formatMoney(cf.expenses, displayCurrency)}
          </div>
          <div className="mt-2 text-xs tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
            Budget: {formatMoney(budgets.total_budgeted, displayCurrency)}
          </div>
        </div>

        <div className="vf-card p-5">
          <div className="text-xs font-medium uppercase tracking-wider mb-2" style={{ color: "var(--vf-ink-muted)" }}>
            Net Savings &amp; Rate
          </div>
          <div
            className="text-2xl font-semibold tracking-tight tabular-nums"
            style={{ color: cf.net_savings >= 0 ? "var(--vf-positive)" : "var(--vf-negative)" }}
          >
            {formatMoney(cf.net_savings, displayCurrency, { signed: true })}
          </div>
          <div className="mt-2 flex items-center justify-between text-xs tabular-nums">
            <span style={{ color: "var(--vf-ink-secondary)" }}>Savings rate: {cf.savings_rate}%</span>
            <span style={{ color: "var(--vf-ink-muted)" }}>1 USD = ₹{Number(data.usd_to_inr_rate).toFixed(2)}</span>
          </div>
        </div>
      </div>

      {/* Main Two-Column Analytical Area */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Net Worth Trend */}
        <div className="vf-card p-6 lg:col-span-2">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight">Net Worth Trajectory</h2>
              <p className="text-xs mt-0.5 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                Assets {formatMoney(nw.total_assets, displayCurrency)} · Liabilities {formatMoney(nw.total_liabilities, displayCurrency)}
              </p>
            </div>
            <button onClick={() => onNavigate("accounts")} className="vf-btn-secondary text-xs py-1.5 px-3">
              View Accounts
            </button>
          </div>

          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={nw.history} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="nwFill" x1="0" y1="0" x2="0" y2="1">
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
                  width={68}
                />
                <Tooltip
                  formatter={(value: any) => [formatMoney(Number(value), displayCurrency), "Net Worth"]}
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
                  dataKey="net_worth"
                  stroke="#0f766e"
                  strokeWidth={2.2}
                  fill="url(#nwFill)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Budget Pace Card */}
        <div className="vf-card p-6 flex flex-col">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight">Monthly Budgets</h2>
              <p className="text-xs mt-0.5 tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                Day {budgets.day_of_month} of {budgets.days_in_month} ({budgets.pace_expected_pct}% elapsed)
              </p>
            </div>
            <button onClick={() => onNavigate("budgets")} className="text-xs font-medium" style={{ color: "var(--vf-brand)" }}>
              Manage
            </button>
          </div>

          <div className="space-y-3.5 flex-1">
            {budgets.items.slice(0, 6).map((b: any) => {
              const barColor =
                b.pace_status === "over_budget"
                  ? "var(--vf-negative)"
                  : b.pace_status === "watch"
                  ? "var(--vf-warning)"
                  : "var(--vf-brand)";
              return (
                <div key={b.category_id}>
                  <div className="flex items-center justify-between text-xs mb-1">
                    <span className="font-medium truncate pr-2">{b.category_name}</span>
                    <span className="tabular-nums" style={{ color: "var(--vf-ink-secondary)" }}>
                      {formatMoney(b.spent_amount, displayCurrency)} / {formatMoney(b.effective_limit, displayCurrency)}
                    </span>
                  </div>
                  <div className="relative h-2 rounded-full overflow-hidden" style={{ backgroundColor: "var(--vf-surface-subtle)" }}>
                    <div
                      className="h-full rounded-full transition-all"
                      style={{
                        width: `${Math.min(100, b.percent_used)}%`,
                        backgroundColor: barColor,
                      }}
                    />
                    <div
                      title={`Expected pace (${budgets.pace_expected_pct}%)`}
                      className="absolute top-0 bottom-0 w-0.5"
                      style={{
                        left: `${Math.min(99, budgets.pace_expected_pct)}%`,
                        backgroundColor: "var(--vf-ink)",
                        opacity: 0.35,
                      }}
                    />
                  </div>
                </div>
              );
            })}
            {budgets.items.length === 0 && (
              <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                No monthly budgets configured yet.
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Bottom Row: Statement Freshness + Upcoming Bills + Recent Transactions */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* 8-Institution Statement Freshness */}
        <div className="vf-card p-6">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight">Statement Freshness</h2>
              <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
                100% offline local imports
              </p>
            </div>
            <button onClick={() => onNavigate("import")} className="vf-btn-secondary text-xs py-1.5 px-2.5">
              <Upload className="w-3.5 h-3.5" /> Import
            </button>
          </div>
          <div className="space-y-2.5">
            {data.institution_freshness.map((inst: any) => {
              const badgeStyle =
                inst.status === "fresh"
                  ? { bg: "var(--vf-positive-soft)", fg: "var(--vf-positive)", label: `${inst.days_since_import}d ago` }
                  : inst.status === "aging"
                  ? { bg: "var(--vf-warning-soft)", fg: "var(--vf-warning)", label: `${inst.days_since_import}d ago` }
                  : inst.status === "due"
                  ? { bg: "var(--vf-negative-soft)", fg: "var(--vf-negative)", label: `${inst.days_since_import}d · due` }
                  : { bg: "var(--vf-surface-subtle)", fg: "var(--vf-ink-muted)", label: "Not imported" };
              return (
                <div key={inst.id} className="flex items-center justify-between text-sm py-1">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: inst.logo_color }} />
                    <span className="truncate font-medium text-xs sm:text-sm">{inst.name}</span>
                    <span className="text-[11px] uppercase" style={{ color: "var(--vf-ink-muted)" }}>
                      {inst.currency}
                    </span>
                  </div>
                  <span className="vf-badge tabular-nums" style={{ backgroundColor: badgeStyle.bg, color: badgeStyle.fg }}>
                    {inst.status === "fresh" ? <CheckCircle2 className="w-3 h-3" /> : <Clock className="w-3 h-3" />}
                    {badgeStyle.label}
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Upcoming Recurring Bills */}
        <div className="vf-card p-6">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <CalendarClock className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
              <h2 className="text-base font-semibold tracking-tight">Upcoming Bills</h2>
            </div>
            <button onClick={() => onNavigate("recurring")} className="text-xs font-medium" style={{ color: "var(--vf-brand)" }}>
              View all
            </button>
          </div>
          <div className="space-y-3">
            {data.upcoming_bills.slice(0, 6).map((b: any) => (
              <div key={b.id} className="flex items-center justify-between text-sm">
                <div className="min-w-0 pr-2">
                  <div className="font-medium truncate flex items-center gap-1.5">
                    {b.merchant_name}
                    {b.status === "price_changed" && (
                      <span
                        className="vf-badge text-[10px]"
                        style={{ backgroundColor: "var(--vf-negative-soft)", color: "var(--vf-negative)" }}
                      >
                        <AlertTriangle className="w-3 h-3" /> Price hike
                      </span>
                    )}
                  </div>
                  <div className="text-xs capitalize" style={{ color: "var(--vf-ink-muted)" }}>
                    {formatShortDate(b.next_expected_date)} · {b.cadence}
                  </div>
                </div>
                <div className="font-medium tabular-nums shrink-0">
                  {formatMoney(b.display_amount, displayCurrency)}
                </div>
              </div>
            ))}
            {data.upcoming_bills.length === 0 && (
              <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                Import 2+ months of statements to auto-detect recurring bills.
              </p>
            )}
          </div>
        </div>

        {/* Recent Transactions */}
        <div className="vf-card p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-semibold tracking-tight">Recent Activity</h2>
            <button onClick={() => onNavigate("transactions")} className="text-xs font-medium" style={{ color: "var(--vf-brand)" }}>
              Full ledger
            </button>
          </div>
          <div className="space-y-3">
            {data.recent_transactions.slice(0, 7).map((tx: any) => (
              <div key={tx.id} className="flex items-center justify-between text-sm">
                <div className="min-w-0 pr-2">
                  <div className="font-medium truncate">{tx.merchant_name}</div>
                  <div className="text-xs truncate" style={{ color: "var(--vf-ink-muted)" }}>
                    {formatShortDate(tx.posted_date)} · {tx.category_name}
                  </div>
                </div>
                <div
                  className="font-medium tabular-nums shrink-0"
                  style={{
                    color: tx.is_transfer
                      ? "var(--vf-ink-muted)"
                      : tx.display_amount > 0
                      ? "var(--vf-positive)"
                      : "var(--vf-ink)",
                  }}
                >
                  {formatMoney(tx.display_amount, displayCurrency, { signed: tx.display_amount > 0 })}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
