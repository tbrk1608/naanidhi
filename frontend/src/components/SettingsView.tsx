"use client";

import React, { useEffect, useState } from "react";
import { Check, Coins, Database, Lock, Pencil, Plus, RefreshCw, Shield, Tag, Trash2, X } from "lucide-react";
import { api, CurrencyItem } from "@/lib/api";
import { formatShortDate, getCurrencySymbol, registerCurrencies } from "@/lib/format";

interface SettingsViewProps {
  onConfigChanged: () => void;
}

const CURRENCY_QUICK_PRESETS = [
  { code: "EUR", name: "Euro", symbol: "€" },
  { code: "GBP", name: "British Pound", symbol: "£" },
  { code: "CAD", name: "Canadian Dollar", symbol: "CA$" },
  { code: "AUD", name: "Australian Dollar", symbol: "A$" },
  { code: "JPY", name: "Japanese Yen", symbol: "¥" },
  { code: "SGD", name: "Singapore Dollar", symbol: "S$" },
  { code: "AED", name: "UAE Dirham", symbol: "د.إ" },
  { code: "CHF", name: "Swiss Franc", symbol: "CHF" },
  { code: "MXN", name: "Mexican Peso", symbol: "MX$" },
];

const CATEGORY_GROUPS = ["Income", "Fixed", "Flexible", "Savings", "Transfer"] as const;

const GROUP_COLORS: Record<string, string> = {
  Income: "#059669",
  Fixed: "#2563eb",
  Flexible: "#d97706",
  Savings: "#7c3aed",
  Transfer: "#64748b",
};

interface CategoryItem {
  id: string;
  parent_id: string | null;
  parent_name: string | null;
  group_name: string;
  name: string;
  icon: string;
  color: string;
  is_system: boolean;
  sort_order: number;
}

export function SettingsView({ onConfigChanged }: SettingsViewProps) {
  const [config, setConfig] = useState<any>(null);
  const [currencies, setCurrencies] = useState<CurrencyItem[]>([]);
  const [fxRates, setFxRates] = useState<any[]>([]);
  const [auth, setAuth] = useState<any>(null);
  const [categories, setCategories] = useState<CategoryItem[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [ollamaUrl, setOllamaUrl] = useState("");
  const [ollamaModel, setOllamaModel] = useState("");

  // Add/update custom currency state
  const [newCurrCode, setNewCurrCode] = useState("");
  const [newCurrName, setNewCurrName] = useState("");
  const [newCurrSymbol, setNewCurrSymbol] = useState("");
  const [newCurrRate, setNewCurrRate] = useState("");
  const [savingCurr, setSavingCurr] = useState(false);

  // FX pair rate form state
  const [fxDate, setFxDate] = useState(new Date().toISOString().slice(0, 10));
  const [fxBase, setFxBase] = useState("USD");
  const [fxQuote, setFxQuote] = useState("INR");
  const [fxVal, setFxVal] = useState("86.50");
  const [currPass, setCurrPass] = useState("");
  const [newPass, setNewPass] = useState("");

  // Add category form state
  const [newCatGroup, setNewCatGroup] = useState<string>("Flexible");
  const [newCatParentId, setNewCatParentId] = useState<string>("");
  const [newCatName, setNewCatName] = useState("");
  const [newCatColor, setNewCatColor] = useState("#2563eb");
  const [newCatSort, setNewCatSort] = useState("100");
  const [savingCat, setSavingCat] = useState(false);

  // Edit category modal/inline state
  const [editingCat, setEditingCat] = useState<CategoryItem | null>(null);
  const [editGroup, setEditGroup] = useState<string>("Flexible");
  const [editParentId, setEditParentId] = useState<string>("");
  const [editName, setEditName] = useState("");
  const [editColor, setEditColor] = useState("#475569");
  const [editSort, setEditSort] = useState("100");

  function notifySuccess(msg: string) {
    setErrorMsg(null);
    setStatusMsg(msg);
  }

  function notifyError(err: unknown, fallback: string) {
    setStatusMsg(null);
    setErrorMsg(err instanceof Error ? err.message : fallback);
  }

  async function load() {
    const [cfg, currList, fx, a, cats] = await Promise.all([
      api.getConfig(),
      api.listCurrencies(),
      api.listFxRates(),
      api.authStatus(),
      api.listCategories(),
    ]);
    setConfig(cfg);
    setCurrencies(currList);
    registerCurrencies(currList);
    setFxRates(fx);
    setAuth(a);
    setCategories(cats);
    setOllamaUrl(cfg.ollama_base_url);
    setOllamaModel(cfg.ollama_model);
    if (fxBase === "USD" && fxQuote === "INR") {
      setFxVal(String(cfg.usd_to_inr_rate));
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function saveOllama(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.updateConfig({ ollama_base_url: ollamaUrl, ollama_model: ollamaModel });
      notifySuccess("Saved local Ollama configuration.");
      onConfigChanged();
    } catch (err) {
      notifyError(err, "Unable to save Ollama settings.");
    }
  }

  async function saveCurrency(e: React.FormEvent) {
    e.preventDefault();
    const code = newCurrCode.trim().toUpperCase();
    if (code.length !== 3) {
      notifyError(new Error("Currency code must be 3 letters (e.g. EUR, GBP, CAD)."), "Invalid code.");
      return;
    }
    setSavingCurr(true);
    try {
      await api.upsertCurrency({
        code,
        name: newCurrName.trim() || undefined,
        symbol: newCurrSymbol.trim() || undefined,
        rate_from_usd: newCurrRate.trim() ? newCurrRate.trim() : undefined,
        rate_date: fxDate,
      });
      setNewCurrCode("");
      setNewCurrName("");
      setNewCurrSymbol("");
      setNewCurrRate("");
      notifySuccess(
        newCurrRate.trim() && code !== "USD"
          ? `Saved currency ${code} with rate 1 USD = ${newCurrRate.trim()} ${code}.`
          : `Saved currency ${code}.`
      );
      await load();
      onConfigChanged();
    } catch (err) {
      notifyError(err, "Unable to save currency.");
    } finally {
      setSavingCurr(false);
    }
  }

  async function handleDeleteCurrency(code: string) {
    const confirmed = window.confirm(
      `Remove currency ${code} and its exchange rates? (Accounts using ${code} must be changed first.)`
    );
    if (!confirmed) return;
    try {
      await api.deleteCurrency(code);
      if (fxBase === code) setFxBase("USD");
      if (fxQuote === code) setFxQuote("USD");
      notifySuccess(`Removed currency ${code}.`);
      await load();
      onConfigChanged();
    } catch (err) {
      notifyError(err, `Unable to remove currency ${code}.`);
    }
  }

  async function saveFx(e: React.FormEvent) {
    e.preventDefault();
    if (fxBase === fxQuote) {
      notifyError(new Error("From and To currencies must be different."), "Invalid pair.");
      return;
    }
    try {
      await api.upsertFxRate({
        rate_date: fxDate,
        base_currency: fxBase,
        quote_currency: fxQuote,
        rate: fxVal,
        source: "manual",
      });
      notifySuccess(`Saved offline FX rate: 1 ${fxBase} = ${fxVal} ${fxQuote} (${fxDate}).`);
      await load();
      onConfigChanged();
    } catch (err) {
      notifyError(err, "Unable to save FX rate.");
    }
  }

  async function savePassphrase(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await api.updatePassphrase(currPass || null, newPass || null);
      setCurrPass("");
      setNewPass("");
      notifySuccess(res.passphrase_enabled ? "Local passphrase lock enabled." : "Passphrase lock removed.");
      await load();
      onConfigChanged();
    } catch (err) {
      notifyError(err, "Unable to update passphrase.");
    }
  }

  async function handleAddCategory(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = newCatName.trim();
    if (!trimmed) return;
    setSavingCat(true);
    try {
      await api.createCategory({
        group_name: newCatGroup,
        parent_id: newCatParentId || null,
        name: trimmed,
        color: newCatColor,
        sort_order: Number.parseInt(newCatSort, 10) || 100,
      });
      setNewCatName("");
      setNewCatParentId("");
      notifySuccess(`Added category "${trimmed}".`);
      await load();
      onConfigChanged();
    } catch (err) {
      notifyError(err, "Unable to create category.");
    } finally {
      setSavingCat(false);
    }
  }

  function startEditCategory(cat: CategoryItem) {
    setEditingCat(cat);
    setEditGroup(cat.group_name);
    setEditParentId(cat.parent_id || "");
    setEditName(cat.name);
    setEditColor(cat.color || "#475569");
    setEditSort(String(cat.sort_order ?? 100));
  }

  async function handleUpdateCategory(e: React.FormEvent) {
    e.preventDefault();
    if (!editingCat) return;
    const trimmed = editName.trim();
    if (!trimmed) return;
    setSavingCat(true);
    try {
      await api.updateCategory(editingCat.id, {
        group_name: editGroup,
        name: trimmed,
        parent_id: editParentId || null,
        clear_parent: !editParentId,
        color: editColor,
        sort_order: Number.parseInt(editSort, 10) || 100,
      });
      setEditingCat(null);
      notifySuccess(`Updated category "${trimmed}".`);
      await load();
      onConfigChanged();
    } catch (err) {
      notifyError(err, "Unable to update category.");
    } finally {
      setSavingCat(false);
    }
  }

  async function handleDeleteCategory(cat: CategoryItem) {
    const confirmed = window.confirm(
      `Delete category "${cat.name}"? Any transactions using it will become uncategorized, and any subcategories under it will move to top-level.`
    );
    if (!confirmed) return;
    try {
      await api.deleteCategory(cat.id);
      if (editingCat?.id === cat.id) setEditingCat(null);
      notifySuccess(`Deleted category "${cat.name}".`);
      await load();
      onConfigChanged();
    } catch (err) {
      notifyError(err, "Unable to delete category.");
    }
  }

  // Potential parents in the same group (exclude self & descendants when editing)
  function getDescendantIds(rootId: string): Set<string> {
    const excluded = new Set<string>([rootId]);
    let changed = true;
    while (changed) {
      changed = false;
      for (const c of categories) {
        if (c.parent_id && excluded.has(c.parent_id) && !excluded.has(c.id)) {
          excluded.add(c.id);
          changed = true;
        }
      }
    }
    return excluded;
  }

  const addParentOptions = categories.filter((c) => c.group_name === newCatGroup);
  const editExcludedIds = editingCat ? getDescendantIds(editingCat.id) : new Set<string>();
  const editParentOptions = categories.filter(
    (c) => c.group_name === editGroup && !editExcludedIds.has(c.id)
  );

  // Build grouped tree for display
  const byId = new Map(categories.map((c) => [c.id, c]));
  const childrenByParent = new Map<string, CategoryItem[]>();
  for (const c of categories) {
    if (c.parent_id && byId.has(c.parent_id)) {
      const list = childrenByParent.get(c.parent_id) || [];
      list.push(c);
      childrenByParent.set(c.parent_id, list);
    }
  }

  function renderCategoryRows(cat: CategoryItem, depth = 0): React.ReactNode[] {
    const rows: React.ReactNode[] = [];
    const isEditing = editingCat?.id === cat.id;

    rows.push(
      <div
        key={cat.id}
        className="flex items-center justify-between gap-2 px-3 py-2 border-b last:border-b-0 text-xs"
        style={{
          borderColor: "var(--vf-border)",
          paddingLeft: `${12 + depth * 22}px`,
          backgroundColor: isEditing ? "var(--vf-brand-soft)" : undefined,
        }}
      >
        <div className="flex items-center gap-2 min-w-0">
          {depth > 0 && (
            <span className="select-none" style={{ color: "var(--vf-ink-muted)" }}>
              ↳
            </span>
          )}
          <span
            className="w-2.5 h-2.5 rounded-full shrink-0"
            style={{ backgroundColor: cat.color || "#475569" }}
          />
          <span className="font-medium truncate">{cat.name}</span>
          {cat.is_system && (
            <span
              className="text-[10px] px-1.5 py-0.5 rounded-full shrink-0"
              style={{ backgroundColor: "var(--vf-surface-2, rgba(100,116,139,0.12))", color: "var(--vf-ink-muted)" }}
            >
              System
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="tabular-nums text-[10px] mr-1" style={{ color: "var(--vf-ink-muted)" }}>
            #{cat.sort_order}
          </span>
          <button
            type="button"
            title="Edit category"
            onClick={() => (isEditing ? setEditingCat(null) : startEditCategory(cat))}
            className="vf-btn-secondary p-1"
          >
            {isEditing ? <X className="w-3.5 h-3.5" /> : <Pencil className="w-3.5 h-3.5" />}
          </button>
          <button
            type="button"
            title={cat.is_system ? "System categories cannot be deleted" : "Delete category"}
            disabled={cat.is_system}
            onClick={() => handleDeleteCategory(cat)}
            className="vf-btn-secondary p-1 disabled:opacity-35 disabled:cursor-not-allowed"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    );

    if (isEditing) {
      rows.push(
        <form
          key={`${cat.id}-edit`}
          onSubmit={handleUpdateCategory}
          className="p-3 border-b grid grid-cols-1 sm:grid-cols-12 gap-2 items-end text-xs"
          style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-brand-soft)" }}
        >
          <div className="sm:col-span-3">
            <label className="block text-[11px] font-medium mb-1">Name</label>
            <input
              className="vf-input w-full text-xs"
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              required
            />
          </div>
          <div className="sm:col-span-2">
            <label className="block text-[11px] font-medium mb-1">Group</label>
            <select
              className="vf-input w-full text-xs"
              value={editGroup}
              onChange={(e) => {
                setEditGroup(e.target.value);
                setEditParentId("");
              }}
            >
              {CATEGORY_GROUPS.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-3">
            <label className="block text-[11px] font-medium mb-1">Parent Category</label>
            <select
              className="vf-input w-full text-xs"
              value={editParentId}
              onChange={(e) => setEditParentId(e.target.value)}
            >
              <option value="">None (top-level)</option>
              {editParentOptions.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.parent_name ? `${p.parent_name} › ${p.name}` : p.name}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-1">
            <label className="block text-[11px] font-medium mb-1">Color</label>
            <input
              type="color"
              className="h-8 w-full rounded cursor-pointer border p-0.5"
              style={{ borderColor: "var(--vf-border)" }}
              value={editColor}
              onChange={(e) => setEditColor(e.target.value)}
            />
          </div>
          <div className="sm:col-span-1">
            <label className="block text-[11px] font-medium mb-1">Order</label>
            <input
              type="number"
              className="vf-input w-full text-xs tabular-nums"
              value={editSort}
              onChange={(e) => setEditSort(e.target.value)}
            />
          </div>
          <div className="sm:col-span-2 flex gap-1.5 justify-end">
            <button type="submit" disabled={savingCat} className="vf-btn-primary text-xs py-1.5 px-2.5">
              <Check className="w-3.5 h-3.5" /> Save
            </button>
            <button
              type="button"
              onClick={() => setEditingCat(null)}
              className="vf-btn-secondary text-xs py-1.5 px-2"
            >
              Cancel
            </button>
          </div>
        </form>
      );
    }

    const children = (childrenByParent.get(cat.id) || []).sort(
      (a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)
    );
    for (const child of children) {
      rows.push(...renderCategoryRows(child, depth + 1));
    }

    return rows;
  }

  return (
    <div className="space-y-6 max-w-4xl">
      {statusMsg && (
        <div className="vf-card p-3.5 text-xs" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
          {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div
          className="vf-card p-3.5 text-xs flex items-center justify-between gap-3"
          style={{ backgroundColor: "rgba(220, 38, 38, 0.1)", color: "#dc2626" }}
        >
          <span>{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg(null)} className="shrink-0">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Categories & Subcategories Manager */}
      <div className="vf-card p-6 space-y-5">
        <div>
          <div className="flex items-center gap-2">
            <Tag className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
            <h2 className="text-base font-semibold">Categories &amp; Subcategories</h2>
          </div>
          <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
            Organize spending and income with custom categories or nest subcategories under an existing category. Changes apply immediately to Transactions, Budgets, and Rules.
          </p>
        </div>

        <form onSubmit={handleAddCategory} className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-end">
          <div className="sm:col-span-2">
            <label className="block text-xs font-medium mb-1">Group</label>
            <select
              className="vf-input w-full text-xs"
              value={newCatGroup}
              onChange={(e) => {
                setNewCatGroup(e.target.value);
                setNewCatParentId("");
                setNewCatColor(GROUP_COLORS[e.target.value] || "#475569");
              }}
            >
              {CATEGORY_GROUPS.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-3">
            <label className="block text-xs font-medium mb-1">Parent (optional)</label>
            <select
              className="vf-input w-full text-xs"
              value={newCatParentId}
              onChange={(e) => setNewCatParentId(e.target.value)}
            >
              <option value="">None (top-level category)</option>
              {addParentOptions.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.parent_name ? `${p.parent_name} › ${p.name}` : p.name}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-3">
            <label className="block text-xs font-medium mb-1">Name</label>
            <input
              className="vf-input w-full text-xs"
              placeholder={newCatParentId ? "e.g. Coffee Shops" : "e.g. Pets"}
              value={newCatName}
              onChange={(e) => setNewCatName(e.target.value)}
              required
            />
          </div>
          <div className="sm:col-span-1">
            <label className="block text-xs font-medium mb-1">Color</label>
            <input
              type="color"
              className="h-9 w-full rounded cursor-pointer border p-0.5"
              style={{ borderColor: "var(--vf-border)" }}
              value={newCatColor}
              onChange={(e) => setNewCatColor(e.target.value)}
            />
          </div>
          <div className="sm:col-span-1">
            <label className="block text-xs font-medium mb-1">Order</label>
            <input
              type="number"
              className="vf-input w-full text-xs tabular-nums"
              value={newCatSort}
              onChange={(e) => setNewCatSort(e.target.value)}
            />
          </div>
          <div className="sm:col-span-2">
            <button type="submit" disabled={savingCat} className="vf-btn-primary text-xs w-full justify-center">
              <Plus className="w-3.5 h-3.5" /> Add
            </button>
          </div>
        </form>

        <div className="space-y-4">
          {CATEGORY_GROUPS.map((group) => {
            const groupCats = categories.filter((c) => c.group_name === group);
            const roots = groupCats
              .filter((c) => !c.parent_id || !byId.has(c.parent_id))
              .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name));

            return (
              <div
                key={group}
                className="rounded-lg border overflow-hidden"
                style={{ borderColor: "var(--vf-border)" }}
              >
                <div
                  className="flex items-center justify-between px-3 py-2 border-b text-xs font-semibold"
                  style={{
                    borderColor: "var(--vf-border)",
                    backgroundColor: "var(--vf-surface-2, rgba(100,116,139,0.06))",
                  }}
                >
                  <div className="flex items-center gap-2">
                    <span
                      className="w-2 h-2 rounded-full"
                      style={{ backgroundColor: GROUP_COLORS[group] || "#475569" }}
                    />
                    <span>{group}</span>
                  </div>
                  <span className="font-normal tabular-nums" style={{ color: "var(--vf-ink-muted)" }}>
                    {groupCats.length} {groupCats.length === 1 ? "category" : "categories"}
                  </span>
                </div>
                {roots.length === 0 ? (
                  <div className="px-3 py-3 text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    No categories in {group} yet.
                  </div>
                ) : (
                  <div>{roots.flatMap((r) => renderCategoryRows(r, 0))}</div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Currencies & Offline Exchange Rates */}
      <div className="vf-card p-6 space-y-5">
        <div>
          <div className="flex items-center gap-2">
            <Coins className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
            <h2 className="text-base font-semibold">Currencies &amp; Offline Exchange Rates</h2>
          </div>
          <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
            Add any currency (EUR, GBP, CAD, AUD, JPY, custom 3-letter codes, etc.) and define local exchange rates. Conversions automatically support direct, inverse, and cross-currency pairs with zero external API calls.
          </p>
        </div>

        {/* Active Currencies */}
        <div className="space-y-2.5">
          <div className="text-xs font-semibold">Configured Currencies ({currencies.length})</div>
          <div className="flex flex-wrap gap-2">
            {currencies.map((c) => (
              <div
                key={c.code}
                className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs"
                style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
              >
                <span className="font-semibold">
                  {c.code} ({c.symbol || getCurrencySymbol(c.code)})
                </span>
                <span style={{ color: "var(--vf-ink-muted)" }}>{c.name}</span>
                {c.code !== "USD" && c.latest_rate_from_usd && (
                  <span className="tabular-nums text-[11px]" style={{ color: "var(--vf-brand)" }}>
                    1 USD = {Number(c.latest_rate_from_usd).toFixed(4).replace(/\.?0+$/, "")} {c.code}
                  </span>
                )}
                {!c.is_default && (
                  <button
                    type="button"
                    title={`Remove ${c.code}`}
                    onClick={() => handleDeleteCurrency(c.code)}
                    className="p-0.5 rounded hover:opacity-75 cursor-pointer"
                    style={{ color: "var(--vf-ink-muted)" }}
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>

        {/* Add Custom Currency */}
        <form
          onSubmit={saveCurrency}
          className="p-4 rounded-xl border space-y-3"
          style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs font-semibold">Add or Update Currency</div>
            <div className="flex flex-wrap items-center gap-1">
              <span className="text-[11px] mr-1" style={{ color: "var(--vf-ink-muted)" }}>
                Quick fill:
              </span>
              {CURRENCY_QUICK_PRESETS.filter((p) => !currencies.some((c) => c.code === p.code))
                .slice(0, 6)
                .map((p) => (
                  <button
                    key={p.code}
                    type="button"
                    onClick={() => {
                      setNewCurrCode(p.code);
                      setNewCurrName(p.name);
                      setNewCurrSymbol(p.symbol);
                    }}
                    className="vf-btn-secondary text-[11px] py-0.5 px-2"
                  >
                    {p.code} {p.symbol}
                  </button>
                ))}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-end">
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-medium mb-1">Code (3 letters)</label>
              <input
                className="vf-input w-full text-xs uppercase"
                placeholder="EUR"
                maxLength={3}
                value={newCurrCode}
                onChange={(e) => setNewCurrCode(e.target.value.toUpperCase().replace(/[^A-Z]/g, ""))}
                required
              />
            </div>
            <div className="sm:col-span-3">
              <label className="block text-[11px] font-medium mb-1">Display Name</label>
              <input
                className="vf-input w-full text-xs"
                placeholder="Euro"
                value={newCurrName}
                onChange={(e) => setNewCurrName(e.target.value)}
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-medium mb-1">Symbol</label>
              <input
                className="vf-input w-full text-xs"
                placeholder="€"
                maxLength={8}
                value={newCurrSymbol}
                onChange={(e) => setNewCurrSymbol(e.target.value)}
              />
            </div>
            <div className="sm:col-span-3">
              <label className="block text-[11px] font-medium mb-1">
                1 USD = ? {newCurrCode || "CUR"}
              </label>
              <input
                type="number"
                step="0.0001"
                min="0"
                className="vf-input w-full text-xs tabular-nums"
                placeholder="e.g. 0.92"
                value={newCurrRate}
                onChange={(e) => setNewCurrRate(e.target.value)}
              />
            </div>
            <div className="sm:col-span-2">
              <button
                type="submit"
                disabled={savingCurr}
                className="vf-btn-primary text-xs w-full justify-center"
              >
                <Plus className="w-3.5 h-3.5" /> Add
              </button>
            </div>
          </div>
        </form>

        {/* Custom FX Rate Entry (Any Pair) */}
        <div className="space-y-3 pt-1">
          <div className="text-xs font-semibold">Add / Update Exchange Rate (Any Currency Pair)</div>
          <form onSubmit={saveFx} className="flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">Effective Date</label>
              <input type="date" className="vf-input text-xs" value={fxDate} onChange={(e) => setFxDate(e.target.value)} required />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">From</label>
              <select
                className="vf-input text-xs"
                value={fxBase}
                onChange={(e) => setFxBase(e.target.value)}
              >
                {currencies.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.code} ({c.symbol || getCurrencySymbol(c.code)})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">To</label>
              <select
                className="vf-input text-xs"
                value={fxQuote}
                onChange={(e) => setFxQuote(e.target.value)}
              >
                {currencies.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.code} ({c.symbol || getCurrencySymbol(c.code)})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">
                1 {fxBase} in {fxQuote}
              </label>
              <input
                type="number"
                step="0.0001"
                min="0"
                className="vf-input w-36 text-xs tabular-nums"
                value={fxVal}
                onChange={(e) => setFxVal(e.target.value)}
                required
              />
            </div>
            <button type="submit" className="vf-btn-primary text-xs">
              Save Rate
            </button>
          </form>
        </div>

        <div className="overflow-x-auto">
          <table className="vf-table w-full text-xs">
            <thead>
              <tr>
                <th>Date</th>
                <th>Pair</th>
                <th>Rate</th>
                <th>Source</th>
                <th className="text-right">Remove</th>
              </tr>
            </thead>
            <tbody>
              {fxRates.slice(0, 15).map((r) => (
                <tr key={r.id}>
                  <td className="tabular-nums">{formatShortDate(r.rate_date)}</td>
                  <td>{r.base_currency} → {r.quote_currency}</td>
                  <td className="tabular-nums font-semibold">
                    {getCurrencySymbol(r.quote_currency)}{" "}
                    {Number(r.rate).toFixed(4).replace(/\.?0+$/, "")}
                  </td>
                  <td style={{ color: "var(--vf-ink-muted)" }}>{r.source}</td>
                  <td className="text-right">
                    <button
                      onClick={async () => {
                        await api.deleteFxRate(r.id);
                        await load();
                        onConfigChanged();
                      }}
                      className="vf-btn-secondary p-1"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
              {fxRates.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-center py-4" style={{ color: "var(--vf-ink-muted)" }}>
                    No manual FX rates stored yet. Add one above to convert between currencies.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Local Ollama AI Config */}
      <form onSubmit={saveOllama} className="vf-card p-6 space-y-4">
        <div>
          <h2 className="text-base font-semibold">Local Ollama AI Configuration</h2>
          <p className="text-xs mt-0.5" style={{ color: "var(--vf-ink-muted)" }}>
            Connects to Ollama running on your host computer (<code>http://host.docker.internal:11434</code>) for GPU acceleration, or <code>http://ollama:11434</code> if using the Docker profile.
          </p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium mb-1">Ollama Base URL</label>
            <input className="vf-input w-full" value={ollamaUrl} onChange={(e) => setOllamaUrl(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Model Name</label>
            <input className="vf-input w-full" value={ollamaModel} onChange={(e) => setOllamaModel(e.target.value)} placeholder="qwen2.5:7b" />
          </div>
        </div>
        <button type="submit" className="vf-btn-primary text-xs">
          Save Ollama Settings
        </button>
      </form>

      {/* Local Passphrase Lock */}
      <form onSubmit={savePassphrase} className="vf-card p-6 space-y-4">
        <div className="flex items-center gap-2">
          <Lock className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
          <h2 className="text-base font-semibold">Local Vault Passphrase Lock</h2>
        </div>
        <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
          Status: <strong>{auth?.passphrase_enabled ? "Protected by local passphrase" : "Unlocked (no passphrase set)"}</strong>. Leave new passphrase blank to disable lock.
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {auth?.passphrase_enabled && (
            <div>
              <label className="block text-xs font-medium mb-1">Current Passphrase</label>
              <input type="password" className="vf-input w-full" value={currPass} onChange={(e) => setCurrPass(e.target.value)} />
            </div>
          )}
          <div>
            <label className="block text-xs font-medium mb-1">New Passphrase (blank to disable)</label>
            <input type="password" className="vf-input w-full" value={newPass} onChange={(e) => setNewPass(e.target.value)} />
          </div>
        </div>
        <button type="submit" className="vf-btn-primary text-xs">
          <Shield className="w-3.5 h-3.5" /> Update Passphrase Lock
        </button>
      </form>

      {/* Demo Data & Encrypted Backups */}
      <div className="vf-card p-6 space-y-4">
        <div className="flex items-center gap-2">
          <Database className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
          <h2 className="text-base font-semibold">Data Management &amp; Encrypted Local Backups</h2>
        </div>
        <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
          Ready to switch from the 8-bank demo dataset to your real statements? Clear demo data below (your 8 institutions, categories, rules, and FX rates stay saved), or run <code>./scripts/backup.sh</code> for an AES-256 encrypted local backup.
        </p>
        <div className="flex flex-wrap gap-3">
          <button
            onClick={async () => {
              await api.clearDemo();
              notifySuccess("Cleared all demo accounts and transactions. Ready for your real statements!");
              onConfigChanged();
            }}
            className="vf-btn-secondary text-xs"
          >
            <Trash2 className="w-3.5 h-3.5" /> Clear Demo Data &amp; Start Fresh
          </button>
          <button
            onClick={async () => {
              await api.resetDemo();
              notifySuccess("Reloaded realistic 6-month 8-bank USD + INR demo dataset.");
              onConfigChanged();
            }}
            className="vf-btn-secondary text-xs"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Reload 8-Bank Demo Dataset
          </button>
        </div>
      </div>
    </div>
  );
}
