"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Send,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api, DisplayCurrency } from "@/lib/api";
import { formatCategoryLabel, formatMoney } from "@/lib/format";

const LEAVE_UNCATEGORIZED = "__uncategorized__";

interface AskAiViewProps {
  displayCurrency: DisplayCurrency;
}

const SUGGESTED_PROMPTS = [
  "What is my current net worth and 6-month change?",
  "How much did I spend this month vs my monthly budget?",
  "Which subscriptions increased in price recently?",
  "Compare my dining and groceries spending over the last 90 days.",
];

function sourceBadge(source?: string) {
  if (source === "history") {
    return { label: "Learned", bg: "var(--vf-positive-soft)", color: "var(--vf-positive)" };
  }
  if (source === "ollama") {
    return { label: "Local AI", bg: "var(--vf-brand-soft)", color: "var(--vf-brand)" };
  }
  if (source === "manual") {
    return { label: "Manual", bg: "var(--vf-warning-soft)", color: "var(--vf-warning)" };
  }
  return { label: "Keyword", bg: "var(--vf-surface-subtle)", color: "var(--vf-ink-muted)" };
}

export function AskAiView({ displayCurrency }: AskAiViewProps) {
  const [status, setStatus] = useState<any>(null);
  const [messages, setMessages] = useState<any[]>([]);
  const [anomalies, setAnomalies] = useState<any>(null);
  const [categories, setCategories] = useState<any[]>([]);
  const [suggestions, setSuggestions] = useState<any[]>([]);
  const [catOverrides, setCatOverrides] = useState<Record<string, string>>({});
  const [saveAsRule, setSaveAsRule] = useState(true);
  const [scanningAi, setScanningAi] = useState(false);
  const [applyingAi, setApplyingAi] = useState(false);
  const [aiScanNote, setAiScanNote] = useState<string | null>(null);
  const [aiPage, setAiPage] = useState(1);
  const [aiTotalPages, setAiTotalPages] = useState(1);
  const [aiTotalMerchants, setAiTotalMerchants] = useState(0);
  const aiAbortRef = useRef<AbortController | null>(null);
  const aiReqIdRef = useRef(0);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);

  const sortedCategories = useMemo(
    () =>
      [...categories].sort((a, b) =>
        formatCategoryLabel(a).localeCompare(formatCategoryLabel(b), undefined, { sensitivity: "base" })
      ),
    [categories]
  );

  async function load() {
    const [st, msgs, anom, sugg, cats] = await Promise.all([
      api.aiStatus(),
      api.aiMessages(),
      api.aiAnomalies(displayCurrency),
      api.aiCategorySuggestions(),
      api.listCategories(),
    ]);
    setStatus(st);
    setMessages(msgs);
    setAnomalies(anom);
    setSuggestions(sugg);
    setCategories(cats);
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

  function getChosenCategory(s: any): string {
    if (Object.prototype.hasOwnProperty.call(catOverrides, s.merchant_name)) {
      return catOverrides[s.merchant_name];
    }
    return s.suggested_category_id || LEAVE_UNCATEGORIZED;
  }

  async function handleScanWithLocalAi(targetPage = 1, useLlm = true) {
    if (aiAbortRef.current) {
      aiAbortRef.current.abort();
    }
    const controller = new AbortController();
    aiAbortRef.current = controller;
    const reqId = ++aiReqIdRef.current;

    setScanningAi(true);
    setAiScanNote(
      useLlm
        ? `Scanning page ${targetPage} with learned history & local Ollama...`
        : `Loading page ${targetPage} with learned history & keywords...`
    );

    let timedOut = false;
    const timer = useLlm
      ? window.setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, 25000)
      : undefined;

    try {
      const res = await api.aiCategorizeSuggestions(20, useLlm, targetPage, controller.signal);
      if (reqId !== aiReqIdRef.current) return;
      setSuggestions(res.suggestions || []);
      setAiPage(res.page || targetPage);
      setAiTotalPages(res.total_pages || 1);
      setAiTotalMerchants(res.total_uncategorized_merchants || 0);
      setCatOverrides({});
      if (res.ollama_error) {
        setAiScanNote(res.ollama_error);
      } else if (res.ollama_used) {
        setAiScanNote(
          `Page ${res.page || targetPage}/${res.total_pages || 1} scanned with local ${res.ollama_model} (${res.total_uncategorized_merchants || 0} uncategorized merchant(s)).`
        );
      } else if ((res.suggestions || []).length > 0) {
        setAiScanNote(
          `Page ${res.page || targetPage}/${res.total_pages || 1} (${res.total_uncategorized_merchants || 0} uncategorized merchant(s)).`
        );
      } else {
        setAiScanNote("No uncategorized merchants found.");
      }
    } catch (err) {
      if (reqId !== aiReqIdRef.current) return;
      if (err instanceof Error && err.name === "AbortError") {
        if (timedOut) {
          await handleScanWithLocalAi(targetPage, false);
          setAiScanNote("Local Ollama took too long — loaded fast history & keyword matches instead.");
        }
        return;
      }
      setAiScanNote(err instanceof Error ? err.message : "Failed to scan uncategorized merchants.");
    } finally {
      if (timer !== undefined) window.clearTimeout(timer);
      if (reqId === aiReqIdRef.current) {
        setScanningAi(false);
      }
    }
  }

  async function acceptSuggestion(s: any) {
    const chosenCatId = getChosenCategory(s);
    if (!chosenCatId || chosenCatId === LEAVE_UNCATEGORIZED) return;
    setApplyingAi(true);
    try {
      const res = await api.aiCategorizeApply([
        {
          merchant_name: s.merchant_name,
          category_id: chosenCatId,
          save_rule: saveAsRule,
          apply_to_all_matching: false,
        },
      ]);
      setSuggestions((prev) => prev.filter((item) => item.merchant_name !== s.merchant_name));
      setAiTotalMerchants((n) => Math.max(0, n - res.applied_merchants));
      setAiScanNote(
        `Categorized ${res.updated_transactions} transaction(s) for "${s.merchant_name}"${
          res.rules_saved > 0 ? " and saved a rule for future imports." : "."
        }`
      );
    } finally {
      setApplyingAi(false);
    }
  }

  async function acceptAllSuggestions() {
    const actionable = suggestions
      .map((s) => ({ s, catId: getChosenCategory(s) }))
      .filter((x) => Boolean(x.catId) && x.catId !== LEAVE_UNCATEGORIZED);
    const leftCount = suggestions.length - actionable.length;
    if (!actionable.length) {
      setAiScanNote("All merchants on this page are set to leave uncategorized.");
      return;
    }
    setApplyingAi(true);
    try {
      const items = actionable.map(({ s, catId }) => ({
        merchant_name: s.merchant_name,
        category_id: catId,
        save_rule: saveAsRule,
        apply_to_all_matching: false,
      }));
      const res = await api.aiCategorizeApply(items);
      const appliedSet = new Set(actionable.map(({ s }) => s.merchant_name));
      setSuggestions((prev) => prev.filter((s) => !appliedSet.has(s.merchant_name)));
      setAiTotalMerchants((n) => Math.max(0, n - res.applied_merchants));
      setAiScanNote(
        `Applied ${res.applied_merchants} merchant(s) (${res.updated_transactions} txns, ${res.rules_saved} rule(s))${
          leftCount > 0 ? ` · ${leftCount} left uncategorized` : ""
        }.`
      );
    } finally {
      setApplyingAi(false);
    }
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
                Calls deterministic PostgreSQL tools so every figure is exact — zero cloud traffic.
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
                Ask anything about your spending, net worth, budgets, subscriptions, or multi-currency accounts.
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

      {/* Right Column: Proactive Anomalies & Smart Local AI Auto-Categorization */}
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
          {anomalies?.price_hikes?.map((h: any) => {
            const isDecrease = Number(h.new_amount) < Number(h.previous_amount);
            return (
              <div
                key={h.merchant}
                className="p-3 rounded-xl text-xs space-y-1"
                style={{ backgroundColor: isDecrease ? "var(--vf-positive-soft)" : "var(--vf-negative-soft)" }}
              >
                <div
                  className="font-semibold"
                  style={{ color: isDecrease ? "var(--vf-positive)" : "var(--vf-negative)" }}
                >
                  {h.merchant} {isDecrease ? "price decrease" : "price increase"}
                </div>
                <div className="tabular-nums">
                  {formatMoney(h.previous_amount, h.currency)} → {formatMoney(h.new_amount, h.currency)}
                </div>
              </div>
            );
          })}
          {!anomalies?.anomalies?.length && !anomalies?.price_hikes?.length && (
            <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
              No unusual spending spikes detected this month.
            </p>
          )}
        </div>

        <div className="vf-card p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-semibold text-sm">
              <Sparkles className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
              Smart Auto-Categorize
            </div>
            <button
              type="button"
              onClick={() => handleScanWithLocalAi(1)}
              disabled={scanningAi}
              className="vf-btn-secondary text-[11px] py-1 px-2.5"
              title="Uses your learned history + local Ollama LLM (100% offline) to classify uncategorized merchants"
            >
              <Sparkles className="w-3 h-3" />
              {scanningAi ? "Scanning..." : "Scan with Local AI"}
            </button>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <label className="flex items-center gap-1.5 cursor-pointer select-none" style={{ color: "var(--vf-ink-secondary)" }}>
              <input
                type="checkbox"
                checked={saveAsRule}
                onChange={(e) => setSaveAsRule(e.target.checked)}
              />
              Save as Rules for future imports
            </label>
            {(() => {
              const readyCount = suggestions.filter((s) => {
                const c = getChosenCategory(s);
                return Boolean(c) && c !== LEAVE_UNCATEGORIZED;
              }).length;
              return suggestions.length > 0 ? (
                <button
                  type="button"
                  disabled={applyingAi || readyCount === 0}
                  onClick={acceptAllSuggestions}
                  className="vf-btn-primary text-[11px] py-1 px-2.5 disabled:opacity-40"
                >
                  <CheckCheck className="w-3 h-3" />
                  Approve Page ({readyCount})
                </button>
              ) : null;
            })()}
          </div>

          {aiScanNote && (
            <div
              className="text-[11px] px-2.5 py-1.5 rounded-lg"
              style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
            >
              {aiScanNote}
            </div>
          )}

          <div className="space-y-2.5 max-h-[380px] overflow-y-auto pr-0.5">
            {suggestions.map((s) => {
              const badge = sourceBadge(s.source);
              const selectedCat = getChosenCategory(s);
              const isUncat = !selectedCat || selectedCat === LEAVE_UNCATEGORIZED;
              return (
                <div
                  key={s.merchant_name}
                  className="vf-card-subtle p-3 text-xs space-y-2"
                  style={{ opacity: isUncat ? 0.78 : 1 }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-semibold truncate">{s.merchant_name}</div>
                      <div className="flex flex-wrap items-center gap-1.5 mt-0.5">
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
                            Low confidence
                          </span>
                        )}
                      </div>
                    </div>
                    <span className="tabular-nums shrink-0 font-medium">
                      {formatMoney(s.sample_amount, s.currency)}
                    </span>
                  </div>

                  {s.reason && (
                    <div className="text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                      {s.reason}
                    </div>
                  )}

                  <div className="flex items-center gap-1.5">
                    <select
                      className="vf-input text-[11px] py-1 px-2 flex-1 min-w-0"
                      value={selectedCat}
                      onChange={(e) =>
                        setCatOverrides((prev) => ({ ...prev, [s.merchant_name]: e.target.value }))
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
                      disabled={applyingAi || isUncat}
                      onClick={() => acceptSuggestion(s)}
                      className="vf-btn-primary text-[11px] py-1 px-2.5 shrink-0 disabled:opacity-40"
                    >
                      <Check className="w-3 h-3" /> Apply
                    </button>
                    <button
                      type="button"
                      disabled={applyingAi || isUncat}
                      onClick={() =>
                        setCatOverrides((prev) => ({
                          ...prev,
                          [s.merchant_name]: LEAVE_UNCATEGORIZED,
                        }))
                      }
                      className="vf-btn-secondary text-[11px] py-1 px-2 shrink-0 disabled:opacity-40"
                      title="Leave this merchant uncategorized"
                    >
                      {isUncat ? "Left" : "Leave"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          {aiTotalPages > 1 && (
            <div className="flex items-center justify-between pt-2 border-t text-[11px]" style={{ borderColor: "var(--vf-border)" }}>
              <span className="tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                Page {aiPage} / {aiTotalPages} ({aiTotalMerchants} left)
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  disabled={applyingAi || aiPage <= 1}
                  onClick={() => handleScanWithLocalAi(Math.max(1, aiPage - 1))}
                  className="vf-btn-secondary text-[11px] py-1 px-2 disabled:opacity-40"
                >
                  <ChevronLeft className="w-3 h-3" /> Prev
                </button>
                <button
                  type="button"
                  disabled={applyingAi || aiPage >= aiTotalPages}
                  onClick={() => handleScanWithLocalAi(Math.min(aiTotalPages, aiPage + 1))}
                  className="vf-btn-secondary text-[11px] py-1 px-2 disabled:opacity-40"
                >
                  Next <ChevronRight className="w-3 h-3" />
                </button>
              </div>
            </div>
          )}

          {suggestions.length === 0 && (
            <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
              Click <strong>Scan with Local AI</strong> to classify any remaining uncategorized merchants using your past mappings and local Ollama.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
