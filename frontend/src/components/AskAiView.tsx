"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, Cpu, Send, Sparkles, Trash2 } from "lucide-react";
import { api, DisplayCurrency } from "@/lib/api";
import { formatMoney } from "@/lib/format";

interface AskAiViewProps {
  displayCurrency: DisplayCurrency;
}

const SUGGESTED_PROMPTS = [
  "What is my current net worth and 6-month change?",
  "How much did I spend this month vs my monthly budget?",
  "Which subscriptions increased in price recently?",
  "Compare my dining and groceries spending over the last 90 days.",
];

export function AskAiView({ displayCurrency }: AskAiViewProps) {
  const [status, setStatus] = useState<any>(null);
  const [messages, setMessages] = useState<any[]>([]);
  const [anomalies, setAnomalies] = useState<any>(null);
  const [suggestions, setSuggestions] = useState<any[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);

  async function load() {
    const [st, msgs, anom, sugg] = await Promise.all([
      api.aiStatus(),
      api.aiMessages(),
      api.aiAnomalies(displayCurrency),
      api.aiCategorySuggestions(),
    ]);
    setStatus(st);
    setMessages(msgs);
    setAnomalies(anom);
    setSuggestions(sugg);
  }

  useEffect(() => {
    load();
  }, [displayCurrency]);

  async function handleSend(text?: string) {
    const q = (text ?? input).trim();
    if (!q || sending) return;
    setSending(true);
    setInput("");
    setMessages((prev) => [
      ...prev,
      { id: `tmp-${Date.now()}`, role: "user", content: q, created_at: new Date().toISOString() },
    ]);
    try {
      const reply = await api.aiChat(q, displayCurrency);
      setMessages((prev) => [...prev, reply]);
    } finally {
      setSending(false);
    }
  }

  async function acceptSuggestion(s: any) {
    await api.createRule({
      name: `${s.merchant_name} -> ${s.suggested_category_name}`,
      priority: 80,
      conditions: { merchant_contains: s.merchant_name },
      actions: { category_id: s.suggested_category_id },
      enabled: true,
    });
    await api.applyAllRules();
    load();
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      {/* Main Conversational Panel */}
      <div className="vf-card p-6 lg:col-span-2 flex flex-col min-h-[580px]">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4 mb-4 border-b" style={{ borderColor: "var(--vf-border)" }}>
          <div className="flex items-center gap-2.5">
            <div
              className="w-9 h-9 rounded-xl flex items-center justify-center"
              style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
            >
              <Cpu className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold tracking-tight">Ask Your Money (100% Local AI)</h2>
              <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                Calls deterministic PostgreSQL tools so every dollar &amp; rupee figure is exact.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {status && (
              <span
                className="vf-badge text-[11px]"
                style={{
                  backgroundColor: status.reachable ? "var(--vf-positive-soft)" : "var(--vf-warning-soft)",
                  color: status.reachable ? "var(--vf-positive)" : "var(--vf-warning)",
                }}
              >
                {status.reachable
                  ? `Ollama Connected (${status.configured_model})`
                  : "Ollama Offline · Exact Local Fallback"}
              </span>
            )}
            <button
              onClick={async () => {
                await api.clearAiMessages();
                setMessages([]);
              }}
              className="vf-btn-secondary p-1.5"
              title="Clear chat history"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 space-y-4 overflow-y-auto mb-4 pr-1">
          {messages.length === 0 && (
            <div className="py-8 space-y-4">
              <p className="text-sm text-center" style={{ color: "var(--vf-ink-secondary)" }}>
                Ask anything about your spending, net worth, budgets, subscriptions, or US vs. India accounts.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {SUGGESTED_PROMPTS.map((p) => (
                  <button
                    key={p}
                    onClick={() => handleSend(p)}
                    className="vf-card-subtle p-3 text-left text-xs hover:opacity-85 transition cursor-pointer"
                  >
                    {p}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => (
            <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
              <div
                className="max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed space-y-2"
                style={{
                  backgroundColor: m.role === "user" ? "var(--vf-brand)" : "var(--vf-surface-subtle)",
                  color: m.role === "user" ? "#ffffff" : "var(--vf-ink)",
                }}
              >
                <div className="whitespace-pre-wrap">{m.content}</div>
                {m.tool_calls && m.tool_calls.length > 0 && (
                  <details className="text-[11px] opacity-85 pt-1 border-t" style={{ borderColor: "var(--vf-border)" }}>
                    <summary className="cursor-pointer font-medium">
                      Verified via {m.tool_calls.length} local SQL tool call(s)
                    </summary>
                    <pre className="mt-2 overflow-x-auto text-[11px] p-2 rounded bg-black/5 dark:bg-white/5">
                      {JSON.stringify(m.tool_calls, null, 2)}
                    </pre>
                  </details>
                )}
              </div>
            </div>
          ))}
        </div>

        {/* Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSend();
          }}
          className="flex gap-2"
        >
          <input
            className="vf-input flex-1"
            placeholder="Ask a question about your finances..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={sending}
          />
          <button type="submit" disabled={sending || !input.trim()} className="vf-btn-primary px-4">
            <Send className="w-4 h-4" />
            {sending ? "Thinking..." : "Ask"}
          </button>
        </form>
      </div>

      {/* Right Column: Proactive Anomalies & AI Category Suggestions */}
      <div className="space-y-6">
        <div className="vf-card p-5 space-y-3">
          <div className="flex items-center gap-2 font-semibold text-sm">
            <AlertTriangle className="w-4 h-4" style={{ color: "var(--vf-warning)" }} />
            Spending Anomalies &amp; Alerts
          </div>
          {anomalies?.anomalies?.map((a: any) => (
            <div
              key={a.category}
              className="p-3 rounded-xl text-xs space-y-1"
              style={{ backgroundColor: "var(--vf-warning-soft)" }}
            >
              <div className="font-semibold flex justify-between">
                <span>{a.category}</span>
                <span className="tabular-nums" style={{ color: "var(--vf-negative)" }}>
                  +{a.percent_above_avg}% vs avg
                </span>
              </div>
              <div className="tabular-nums" style={{ color: "var(--vf-ink-secondary)" }}>
                This month: {formatMoney(a.current_month_spent, displayCurrency)} · 5M avg:{" "}
                {formatMoney(a.historical_avg, displayCurrency)}
              </div>
            </div>
          ))}
          {anomalies?.price_hikes?.map((h: any) => (
            <div
              key={h.merchant}
              className="p-3 rounded-xl text-xs space-y-1"
              style={{ backgroundColor: "var(--vf-negative-soft)" }}
            >
              <div className="font-semibold" style={{ color: "var(--vf-negative)" }}>
                {h.merchant} price increase
              </div>
              <div className="tabular-nums">
                {formatMoney(h.previous_amount, h.currency)} → {formatMoney(h.new_amount, h.currency)}
              </div>
            </div>
          ))}
          {!anomalies?.anomalies?.length && !anomalies?.price_hikes?.length && (
            <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
              No unusual spending spikes detected this month.
            </p>
          )}
        </div>

        <div className="vf-card p-5 space-y-3">
          <div className="flex items-center gap-2 font-semibold text-sm">
            <Sparkles className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
            Smart Category Suggestions
          </div>
          {suggestions.map((s) => (
            <div key={s.transaction_id} className="vf-card-subtle p-3 text-xs space-y-2">
              <div className="flex justify-between">
                <strong className="truncate pr-2">{s.merchant_name}</strong>
                <span className="tabular-nums">{formatMoney(s.sample_amount, s.currency)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span style={{ color: "var(--vf-ink-muted)" }}>
                  Suggest: <strong>{s.suggested_category_name}</strong>
                </span>
                <button onClick={() => acceptSuggestion(s)} className="vf-btn-primary text-[11px] py-1 px-2.5">
                  Apply &amp; Create Rule
                </button>
              </div>
            </div>
          ))}
          {suggestions.length === 0 && (
            <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
              All recognizable merchants are already categorized.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
