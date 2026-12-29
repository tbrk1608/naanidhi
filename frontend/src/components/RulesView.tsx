"use client";

import React, { useEffect, useRef, useState } from "react";
import { Check, Eye, Pencil, Play, Plus, Trash2, X } from "lucide-react";
import { api, CurrencyItem } from "@/lib/api";
import { formatCategoryLabel, formatMoney, formatShortDate } from "@/lib/format";

const EMPTY_FORM = {
  name: "",
  priority: 50,
  merchant_contains: "",
  currency: "",
  account_id: "",
  direction: "",
  rename_merchant: "",
  category_id: "",
  is_transfer: false,
  add_tag: "",
};

export function RulesView({ currencies }: { currencies?: CurrencyItem[] }) {
  const currencyOptions: Array<{ code: string; symbol: string }> =
    currencies && currencies.length > 0
      ? currencies
      : [
          { code: "USD", symbol: "$" },
          { code: "INR", symbol: "₹" },
        ];
  const [rules, setRules] = useState<any[]>([]);
  const [categories, setCategories] = useState<any[]>([]);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [preview, setPreview] = useState<any>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [editingRuleId, setEditingRuleId] = useState<string | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const formRef = useRef<HTMLFormElement | null>(null);

  async function load() {
    const [rList, cList, aList] = await Promise.all([
      api.listRules(),
      api.listCategories(),
      api.listAccounts("USD", "ALL"),
    ]);
    setRules(rList);
    setCategories(cList);
    setAccounts(aList);
  }

  useEffect(() => {
    load();
  }, []);

  function buildPayload() {
    const conditions: Record<string, any> = {};
    if (form.merchant_contains.trim()) conditions.merchant_contains = form.merchant_contains.trim();
    if (form.currency) conditions.currency = form.currency;
    if (form.account_id) conditions.account_id = form.account_id;
    if (form.direction) conditions.direction = form.direction;

    const actions: Record<string, any> = {};
    if (form.rename_merchant.trim()) actions.rename_merchant = form.rename_merchant.trim();
    if (form.category_id) actions.category_id = form.category_id;
    if (form.is_transfer) actions.is_transfer = true;
    if (form.add_tag.trim()) actions.add_tag = form.add_tag.trim();
    return { conditions, actions };
  }

  function startEdit(rule: any) {
    setErrorMsg(null);
    setStatusMsg(null);
    setPreview(null);
    setEditingRuleId(rule.id);
    setForm({
      name: rule.name || "",
      priority: Number(rule.priority ?? 50),
      merchant_contains: rule.conditions?.merchant_contains || "",
      currency: rule.conditions?.currency || "",
      account_id: rule.conditions?.account_id || "",
      direction: rule.conditions?.direction || "",
      rename_merchant: rule.actions?.rename_merchant || "",
      category_id: rule.actions?.category_id || "",
      is_transfer: Boolean(rule.actions?.is_transfer),
      add_tag: rule.actions?.add_tag || "",
    });
    formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function cancelEdit() {
    setEditingRuleId(null);
    setForm(EMPTY_FORM);
    setPreview(null);
    setErrorMsg(null);
  }

  async function handlePreview() {
    setErrorMsg(null);
    try {
      const { conditions } = buildPayload();
      const res = await api.previewRule(conditions);
      setPreview(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to preview rule matches.");
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    try {
      const { conditions, actions } = buildPayload();
      const payload = {
        name: form.name.trim() || `Match "${form.merchant_contains.trim()}"`,
        priority: Number(form.priority),
        conditions,
        actions,
      };

      if (editingRuleId) {
        const updated = await api.updateRule(editingRuleId, payload);
        const applied = await api.applySingleRule(updated.id);
        setStatusMsg(`Updated rule "${updated.name}" and applied to ${applied.updated} transaction(s).`);
        setEditingRuleId(null);
      } else {
        const created = await api.createRule({ ...payload, enabled: true });
        const applied = await api.applySingleRule(created.id);
        setStatusMsg(`Created rule "${created.name}" and updated ${applied.updated} existing transaction(s).`);
      }

      setForm(EMPTY_FORM);
      setPreview(null);
      await load();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Unable to save rule.");
    }
  }

  async function handleApplyAll() {
    setErrorMsg(null);
    try {
      const res = await api.applyAllRules();
      setStatusMsg(`Applied all enabled rules across your ledger (${res.updated} transaction(s) updated).`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Unable to apply rules.");
    }
  }

  const catName = (id?: string) => {
    const found = categories.find((c) => c.id === id);
    return found ? formatCategoryLabel(found) : "—";
  };

  return (
    <div className="space-y-6">
      {/* Rule Builder */}
      <form ref={formRef} onSubmit={handleSubmit} className="vf-card p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold tracking-tight">
              {editingRuleId ? "Edit Auto-Categorization Rule" : "Create Auto-Categorization Rule"}
            </h2>
            <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
              {editingRuleId
                ? "Modify conditions or actions below, then save to re-apply this rule."
                : "Rules run automatically in priority order on every statement import."}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {editingRuleId && (
              <button type="button" onClick={cancelEdit} className="vf-btn-secondary text-xs">
                <X className="w-3.5 h-3.5" /> Cancel Edit
              </button>
            )}
            <button type="button" onClick={handleApplyAll} className="vf-btn-secondary text-xs">
              <Play className="w-3.5 h-3.5" /> Re-run All Rules
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div className="md:col-span-2">
            <label className="block text-xs font-medium mb-1">Rule Name</label>
            <input
              className="vf-input w-full"
              placeholder="e.g. Costco -> Groceries"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">IF Merchant / Raw Contains</label>
            <input
              className="vf-input w-full"
              placeholder="COSTCO"
              value={form.merchant_contains}
              onChange={(e) => setForm({ ...form, merchant_contains: e.target.value })}
              required
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Priority (lower runs first)</label>
            <input
              type="number"
              className="vf-input w-full tabular-nums"
              value={form.priority}
              onChange={(e) => setForm({ ...form, priority: Number(e.target.value) })}
            />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div>
            <label className="block text-xs font-medium mb-1">Optional Account Filter</label>
            <select
              className="vf-input w-full"
              value={form.account_id}
              onChange={(e) => setForm({ ...form, account_id: e.target.value })}
            >
              <option value="">Any Account</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Optional Currency</label>
            <select
              className="vf-input w-full"
              value={form.currency}
              onChange={(e) => setForm({ ...form, currency: e.target.value })}
            >
              <option value="">Any Currency</option>
              {currencyOptions.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.code} ({c.symbol})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">THEN Rename Merchant</label>
            <input
              className="vf-input w-full"
              placeholder="Costco Wholesale"
              value={form.rename_merchant}
              onChange={(e) => setForm({ ...form, rename_merchant: e.target.value })}
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">THEN Assign Category</label>
            <select
              className="vf-input w-full"
              value={form.category_id}
              onChange={(e) => setForm({ ...form, category_id: e.target.value })}
            >
              <option value="">Leave unchanged</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {formatCategoryLabel(c, { includeGroup: true })}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex items-center gap-4">
            <label className="flex items-center gap-1.5 text-xs cursor-pointer">
              <input
                type="checkbox"
                checked={form.is_transfer}
                onChange={(e) => setForm({ ...form, is_transfer: e.target.checked })}
              />
              Mark as Transfer
            </label>
            <input
              className="vf-input text-xs py-1 w-40"
              placeholder="Optional tag (e.g. tax)"
              value={form.add_tag}
              onChange={(e) => setForm({ ...form, add_tag: e.target.value })}
            />
          </div>

          <div className="flex gap-2">
            <button type="button" onClick={handlePreview} className="vf-btn-secondary text-xs">
              <Eye className="w-3.5 h-3.5" /> Preview Matches
            </button>
            <button type="submit" className="vf-btn-primary text-xs">
              {editingRuleId ? (
                <>
                  <Check className="w-3.5 h-3.5" /> Save Changes &amp; Apply
                </>
              ) : (
                <>
                  <Plus className="w-3.5 h-3.5" /> Save &amp; Apply Rule
                </>
              )}
            </button>
          </div>
        </div>

        {statusMsg && (
          <div className="text-xs px-3 py-2 rounded-lg" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
            {statusMsg}
          </div>
        )}
        {errorMsg && (
          <div
            className="text-xs px-3 py-2 rounded-lg flex items-center justify-between gap-2"
            style={{ backgroundColor: "rgba(220, 38, 38, 0.1)", color: "#dc2626" }}
          >
            <span>{errorMsg}</span>
            <button type="button" onClick={() => setErrorMsg(null)}>
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {preview && (
          <div className="vf-card-subtle p-4 space-y-2">
            <div className="text-xs font-semibold">
              Live Preview: {preview.match_count} matching transaction(s)
            </div>
            <div className="max-h-40 overflow-y-auto space-y-1 text-xs">
              {preview.sample.map((s: any) => (
                <div key={s.id} className="flex justify-between">
                  <span className="truncate pr-3">
                    {formatShortDate(s.posted_date)} · <strong>{s.merchant_name}</strong> ({s.raw_description})
                  </span>
                  <span className="tabular-nums shrink-0">{formatMoney(s.amount, s.currency)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </form>

      {/* Active Rules Table */}
      <div className="vf-card overflow-x-auto">
        <table className="vf-table w-full">
          <thead>
            <tr>
              <th>Priority</th>
              <th>Rule</th>
              <th>Conditions</th>
              <th>Actions</th>
              <th className="text-right">Manage</th>
            </tr>
          </thead>
          <tbody>
            {rules.map((r) => {
              const isEditing = editingRuleId === r.id;
              return (
                <tr key={r.id} style={isEditing ? { backgroundColor: "var(--vf-brand-soft)" } : undefined}>
                  <td className="tabular-nums font-medium text-xs">{r.priority}</td>
                  <td className="font-medium">{r.name}</td>
                  <td className="text-xs" style={{ color: "var(--vf-ink-secondary)" }}>
                    {r.conditions.merchant_contains && (
                      <span className="vf-badge mr-1.5" style={{ backgroundColor: "var(--vf-surface-subtle)" }}>
                        contains &ldquo;{r.conditions.merchant_contains}&rdquo;
                      </span>
                    )}
                    {r.conditions.currency && (
                      <span className="vf-badge mr-1.5" style={{ backgroundColor: "var(--vf-surface-subtle)" }}>
                        {r.conditions.currency}
                      </span>
                    )}
                  </td>
                  <td className="text-xs" style={{ color: "var(--vf-ink-secondary)" }}>
                    {r.actions.rename_merchant && (
                      <span className="mr-2">Rename → <strong>{r.actions.rename_merchant}</strong></span>
                    )}
                    {r.actions.category_id && (
                      <span className="vf-badge" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
                        {catName(r.actions.category_id)}
                      </span>
                    )}
                  </td>
                  <td className="text-right whitespace-nowrap">
                    <button
                      type="button"
                      title={isEditing ? "Cancel edit" : "Edit rule"}
                      onClick={() => (isEditing ? cancelEdit() : startEdit(r))}
                      className="vf-btn-secondary p-1.5 mr-1.5"
                    >
                      {isEditing ? <X className="w-3.5 h-3.5" /> : <Pencil className="w-3.5 h-3.5" />}
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        const res = await api.applySingleRule(r.id);
                        setStatusMsg(`Rule "${r.name}" updated ${res.updated} transaction(s).`);
                      }}
                      className="vf-btn-secondary text-xs py-1 px-2.5 mr-1.5"
                    >
                      Apply
                    </button>
                    <button
                      type="button"
                      title="Delete rule"
                      onClick={async () => {
                        await api.deleteRule(r.id);
                        if (editingRuleId === r.id) cancelEdit();
                        load();
                      }}
                      className="vf-btn-secondary p-1.5"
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
    </div>
  );
}
