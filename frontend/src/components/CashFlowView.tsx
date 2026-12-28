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
import { InfoTooltip } from "@/components/InfoTooltip";

interface CashFlowViewProps {
  displayCurrency: DisplayCurrency;
  regionFilter: RegionFilter;
}

export function CashFlowView({ displayCurrency, regionFilter }: CashFlowViewProps) {
  const [months, setMonths] = useState(6);
  const [rangeLabel, setRangeLabel] = useState("6M");
  const [targetMonth, setTargetMonth] = useState<string | undefined>(undefined);
  const [data, setData] = useState<any>(null);

  const rangeOptions = [
    { label: "3M", months: 3 },
    { label: "6M", months: 6 },
    { label: "12M", months: 12 },
    { label: "YTD", months: new Date().getMonth() + 1 },
  ];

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
            {rangeOptions.map((opt) => (
              <button
                key={opt.label}
                onClick={() => {
                  setRangeLabel(opt.label);
                  setMonths(opt.months);
                }}
                className={rangeLabel === opt.label ? "vf-btn-primary text-xs py-1.5 px-3" : "vf-btn-secondary text-xs py-1.5 px-3"}
              >
                {opt.label === "YTD" ? "YTD" : `${opt.label}`}
              </button>
            ))}
          </div>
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
              <Bar dataKey="expenses" name="Spent" fill="#c2410c" radius={[5, 5, 0, 0]} />
              <Bar dataKey="invested" name="Invested" fill="#0f766e" radius={[5, 5, 0, 0]} />
              <Bar dataKey="cash_left" name="Cash Left" fill="#0284c7" radius={[5, 5, 0, 0]} />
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
