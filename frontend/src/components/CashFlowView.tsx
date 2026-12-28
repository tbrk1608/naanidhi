"use client";

import React, { useEffect, useState } from "react";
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
import { api, DisplayCurrency, RegionFilter } from "@/lib/api";
import { formatMoney, formatMonthLabel } from "@/lib/format";

interface CashFlowViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
}

export function CashFlowView({ displayCurrency, regionFilter }: CashFlowViewProps) {
  const [months, setMonths] = useState(6);
  const [targetMonth, setTargetMonth] = useState<string | undefined>(undefined);
  const [data, setData] = useState<any>(null);

  useEffect(() => {
    api.getCashFlow(displayCurrency, regionFilter, months, targetMonth).then(setData);
  }, [displayCurrency, regionFilter, months, targetMonth]);

  if (!data) {
    return <div className="vf-card p-6 h-64 animate-pulse" />;
  }

  const s = data.summary;

  return (
    <div className="space-y-6">
      {/* Header KPI strip */}
      <div className="vf-card p-6">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
          <div>
            <h2 className="text-base font-semibold tracking-tight">
              Cash Flow · {formatMonthLabel(data.active_month)}
            </h2>
            <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
              Click any month below to inspect its category &amp; merchant breakdown.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {[6, 12].map((m) => (
              <button
                key={m}
                onClick={() => setMonths(m)}
                className={months === m ? "vf-btn-primary text-xs py-1.5 px-3" : "vf-btn-secondary text-xs py-1.5 px-3"}
              >
                Last {m} Months
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
          <div className="vf-card-subtle p-4">
            <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>Income</div>
            <div className="text-xl font-semibold tabular-nums mt-1" style={{ color: "var(--vf-positive)" }}>
              {formatMoney(s.income, displayCurrency)}
            </div>
          </div>
          <div className="vf-card-subtle p-4">
            <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>Expenses</div>
            <div className="text-xl font-semibold tabular-nums mt-1">
              {formatMoney(s.expenses, displayCurrency)}
            </div>
          </div>
          <div className="vf-card-subtle p-4">
            <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>Net Savings</div>
            <div
              className="text-xl font-semibold tabular-nums mt-1"
              style={{ color: s.net_savings >= 0 ? "var(--vf-positive)" : "var(--vf-negative)" }}
            >
              {formatMoney(s.net_savings, displayCurrency, { signed: true })}
            </div>
          </div>
          <div className="vf-card-subtle p-4">
            <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>Savings Rate</div>
            <div className="text-xl font-semibold tabular-nums mt-1">{s.savings_rate}%</div>
          </div>
        </div>

        <div className="h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={data.monthly_series}
              onClick={(state) => {
                if (state?.activeLabel) setTargetMonth(String(state.activeLabel));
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
              <Bar dataKey="expenses" name="Expenses" fill="#c2410c" radius={[5, 5, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Category Breakdown & Top Merchants */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="vf-card p-6">
          <h3 className="text-base font-semibold mb-4">
            Spending by Category ({formatMonthLabel(data.active_month)})
          </h3>
          <div className="space-y-3.5">
            {data.by_category.map((cat: any) => (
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
            {data.by_category.length === 0 && (
              <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                No expenses recorded for this month.
              </p>
            )}
          </div>
        </div>

        <div className="vf-card p-6">
          <h3 className="text-base font-semibold mb-4">
            Top Merchants ({formatMonthLabel(data.active_month)})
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
              {data.top_merchants.map((m: any) => (
                <tr key={m.merchant_name}>
                  <td className="font-medium">{m.merchant_name}</td>
                  <td className="text-right tabular-nums text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    {m.count}
                  </td>
                  <td className="text-right tabular-nums font-semibold">
                    {formatMoney(m.amount, displayCurrency)}
                  </td>
                </tr>
              ))}
              {data.top_merchants.length === 0 && (
                <tr>
                  <td colSpan={3} className="text-center py-6 text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    No merchant spend recorded for this month.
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
