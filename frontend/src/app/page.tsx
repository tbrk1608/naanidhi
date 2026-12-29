"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  BarChart3,
  CalendarClock,
  CalendarRange,
  Cpu,
  Landmark,
  LayoutDashboard,
  Lock,
  Moon,
  PieChart,
  RefreshCw,
  Settings,
  Sliders,
  Sun,
  TrendingUp,
  Upload,
  X,
} from "lucide-react";
import { api, CurrencyItem, DisplayCurrency, RegionFilter } from "@/lib/api";
import { getCurrencySymbol, registerCurrencies } from "@/lib/format";
import { AccountsView } from "@/components/AccountsView";
import { AskAiView } from "@/components/AskAiView";
import { AuthGate } from "@/components/AuthGate";
import { BudgetsView } from "@/components/BudgetsView";
import { CashFlowView } from "@/components/CashFlowView";
import { ImportView } from "@/components/ImportView";
import { InvestmentsView } from "@/components/InvestmentsView";
import { OverviewView } from "@/components/OverviewView";
import { RecurringView } from "@/components/RecurringView";
import { RulesView } from "@/components/RulesView";
import { SettingsView } from "@/components/SettingsView";
import { TransactionsView } from "@/components/TransactionsView";
import { YearOverYearView } from "@/components/YearOverYearView";

const DEFAULT_CURRENCIES: CurrencyItem[] = [
  { code: "USD", name: "US Dollar", symbol: "$", is_default: true, latest_rate_from_usd: "1", latest_rate_date: null },
  { code: "INR", name: "Indian Rupee", symbol: "₹", is_default: false, latest_rate_from_usd: null, latest_rate_date: null },
];

const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "investments", label: "Investments", icon: TrendingUp },
  { id: "accounts", label: "Accounts", icon: Landmark },
  { id: "transactions", label: "Transactions", icon: ArrowLeftRight },
  { id: "budgets", label: "Budgets", icon: PieChart },
  { id: "cashflow", label: "Cash Flow", icon: BarChart3 },
  { id: "yoy", label: "Year over Year", icon: CalendarRange },
  { id: "recurring", label: "Recurring", icon: CalendarClock },
  { id: "rules", label: "Rules", icon: Sliders },
  { id: "import", label: "Import", icon: Upload },
  { id: "ai", label: "Ask AI", icon: Cpu },
  { id: "settings", label: "Settings", icon: Settings },
] as const;

export default function VaultFlowApp() {
  const [auth, setAuth] = useState<{ passphrase_enabled: boolean; authenticated: boolean; demo_mode: boolean } | null>(
    null
  );
  const [activeTab, setActiveTab] = useState<string>("overview");
  const [currencies, setCurrencies] = useState<CurrencyItem[]>(DEFAULT_CURRENCIES);
  const [displayCurrency, setDisplayCurrency] = useState<DisplayCurrency>("USD");
  const [regionFilter, setRegionFilter] = useState<RegionFilter>("ALL");
  const [darkMode, setDarkMode] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState<string | null>(null);
  const [refreshErrors, setRefreshErrors] = useState<Array<{ filename: string; error: string }>>([]);

  async function loadCurrencies() {
    try {
      const list = await api.listCurrencies();
      if (list && list.length > 0) {
        registerCurrencies(list);
        setCurrencies(list);
        setDisplayCurrency((prev) => (list.some((c) => c.code === prev) ? prev : list[0].code));
        setRegionFilter((prev) => (prev === "ALL" || list.some((c) => c.code === prev) ? prev : "ALL"));
      }
    } catch {
      // keep existing currency list when locked or offline
    }
  }

  async function handleRefreshFromFolder() {
    setRefreshing(true);
    setRefreshNote(null);
    setRefreshErrors([]);
    try {
      const res = await api.ingestAllWatchedFiles();
      const count = res.imported?.length || 0;
      const errs: Array<{ filename: string; error: string }> = res.errors || [];
      if (errs.length > 0) {
        setRefreshErrors(errs);
      }
      if (count > 0 && errs.length > 0) {
        setRefreshNote(`Imported ${count} file(s); ${errs.length} failed`);
      } else if (count > 0) {
        setRefreshNote(`Imported ${count} new file(s) from ./imports`);
      } else if (errs.length > 0) {
        setRefreshNote(`${errs.length} file(s) failed to import`);
      } else {
        setRefreshNote("Up to date");
      }
      await loadCurrencies();
      setRefreshTick((t) => t + 1);
      setTimeout(() => setRefreshNote(null), 5000);
    } catch (err) {
      setRefreshErrors([
        {
          filename: "./imports refresh",
          error: err instanceof Error ? err.message : "Failed to refresh from local imports folder.",
        },
      ]);
      setRefreshTick((t) => t + 1);
    } finally {
      setRefreshing(false);
    }
  }

  async function loadAuth() {
    try {
      const status = await api.authStatus();
      setAuth(status);
      if (status.authenticated) {
        loadCurrencies();
      }
    } catch {
      setAuth({ passphrase_enabled: false, authenticated: true, demo_mode: false });
      loadCurrencies();
    }
  }

  useEffect(() => {
    loadAuth();
    const savedTheme = typeof window !== "undefined" ? localStorage.getItem("vf_theme") : null;
    if (savedTheme === "dark") {
      setDarkMode(true);
      document.documentElement.classList.add("dark");
    }
  }, []);

  function toggleTheme() {
    setDarkMode((prev) => {
      const next = !prev;
      if (next) {
        document.documentElement.classList.add("dark");
        localStorage.setItem("vf_theme", "dark");
      } else {
        document.documentElement.classList.remove("dark");
        localStorage.setItem("vf_theme", "light");
      }
      return next;
    });
  }

  if (!auth) {
    return <div className="min-h-screen flex items-center justify-center text-sm">Loading VaultFlow...</div>;
  }

  if (!auth.authenticated) {
    return <AuthGate onUnlocked={loadAuth} />;
  }

  const currentNav = NAV_ITEMS.find((n) => n.id === activeTab) || NAV_ITEMS[0];

  return (
    <div className="min-h-screen flex flex-col md:flex-row">
      {/* Left Sidebar */}
      <aside
        className="w-full md:w-60 shrink-0 border-b md:border-b-0 md:border-r flex flex-col"
        style={{ backgroundColor: "var(--vf-surface)", borderColor: "var(--vf-border)" }}
      >
        <div className="px-5 py-5 flex items-center justify-between border-b" style={{ borderColor: "var(--vf-border)" }}>
          <div className="flex items-center gap-2.5">
            <div
              className="w-8 h-8 rounded-lg flex items-center justify-center font-bold text-sm"
              style={{ backgroundColor: "var(--vf-brand)", color: "#ffffff" }}
            >
              V
            </div>
            <div>
              <div className="font-semibold text-sm tracking-tight leading-tight">VaultFlow</div>
              <div className="text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                100% Local · Offline
              </div>
            </div>
          </div>
        </div>

        <nav className="p-3 flex md:flex-col gap-1 overflow-x-auto md:overflow-visible flex-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                id={`nav-${item.id}`}
                onClick={() => setActiveTab(item.id)}
                className="flex items-center gap-2.5 px-3 py-2 rounded-xl text-sm font-medium transition-colors whitespace-nowrap cursor-pointer"
                style={{
                  backgroundColor: active ? "var(--vf-brand-soft)" : "transparent",
                  color: active ? "var(--vf-brand)" : "var(--vf-ink-secondary)",
                }}
              >
                <Icon className="w-4 h-4 shrink-0" />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="hidden md:block p-4 border-t text-[11px] space-y-1" style={{ borderColor: "var(--vf-border)", color: "var(--vf-ink-muted)" }}>
          <div className="font-medium" style={{ color: "var(--vf-ink-secondary)" }}>Zero-Cloud Guarantee</div>
          <div>Bound to 127.0.0.1 · Local Postgres + Ollama</div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Top Bar */}
        <header
          className="px-6 py-3.5 border-b flex flex-wrap items-center justify-between gap-3 sticky top-0 z-20"
          style={{ backgroundColor: "var(--vf-surface)", borderColor: "var(--vf-border)" }}
        >
          <div className="flex items-center gap-3">
            <h1 className="text-lg font-semibold tracking-tight">{currentNav.label}</h1>
            {auth.demo_mode && (
              <span
                className="vf-badge text-[11px]"
                style={{ backgroundColor: "var(--vf-warning-soft)", color: "var(--vf-warning)" }}
              >
                Demo Data · Clear in Settings
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Currency Filter */}
            {currencies.length <= 4 ? (
              <div
                className="inline-flex rounded-lg p-0.5 text-xs border"
                style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
                title="Filter accounts & transactions by original currency"
              >
                {["ALL", ...currencies.map((c) => c.code)].map((r) => (
                  <button
                    key={r}
                    onClick={() => setRegionFilter(r)}
                    className="px-2.5 py-1 rounded-md font-medium transition cursor-pointer"
                    style={{
                      backgroundColor: regionFilter === r ? "var(--vf-surface)" : "transparent",
                      color: regionFilter === r ? "var(--vf-ink)" : "var(--vf-ink-muted)",
                    }}
                  >
                    {r === "ALL" ? "All" : r}
                  </button>
                ))}
              </div>
            ) : (
              <select
                aria-label="Filter by currency"
                title="Filter accounts & transactions by original currency"
                className="vf-input text-xs py-1 px-2"
                value={regionFilter}
                onChange={(e) => setRegionFilter(e.target.value)}
              >
                <option value="ALL">All Currencies</option>
                {currencies.map((c) => (
                  <option key={c.code} value={c.code}>
                    Only {c.code} ({c.symbol || getCurrencySymbol(c.code)})
                  </option>
                ))}
              </select>
            )}

            {/* Display Currency */}
            {currencies.length <= 4 ? (
              <div
                className="inline-flex rounded-lg p-0.5 text-xs border"
                style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
                title="Display totals converted into this currency"
              >
                {currencies.map((c) => (
                  <button
                    key={c.code}
                    onClick={() => setDisplayCurrency(c.code)}
                    className="px-2.5 py-1 rounded-md font-medium transition cursor-pointer"
                    style={{
                      backgroundColor: displayCurrency === c.code ? "var(--vf-surface)" : "transparent",
                      color: displayCurrency === c.code ? "var(--vf-ink)" : "var(--vf-ink-muted)",
                    }}
                  >
                    {c.code} {c.symbol || getCurrencySymbol(c.code)}
                  </button>
                ))}
              </div>
            ) : (
              <select
                aria-label="Display currency"
                title="Display totals converted into this currency"
                className="vf-input text-xs py-1 px-2"
                value={displayCurrency}
                onChange={(e) => setDisplayCurrency(e.target.value)}
              >
                {currencies.map((c) => (
                  <option key={c.code} value={c.code}>
                    Show in {c.code} ({c.symbol || getCurrencySymbol(c.code)})
                  </option>
                ))}
              </select>
            )}

            {refreshNote && (
              <span
                className="vf-badge text-[11px]"
                style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
              >
                {refreshNote}
              </span>
            )}

            <button
              onClick={handleRefreshFromFolder}
              disabled={refreshing}
              className="vf-btn-primary text-xs py-1.5 px-3"
              title="Import new statements from local ./imports folder and refresh data"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
              {refreshing ? "Refreshing..." : "Refresh"}
            </button>

            <button onClick={toggleTheme} className="vf-btn-secondary p-2" title="Toggle dark/light theme">
              {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>

            {auth.passphrase_enabled && (
              <button
                onClick={async () => {
                  await api.lock();
                  loadAuth();
                }}
                className="vf-btn-secondary p-2"
                title="Lock Vault"
              >
                <Lock className="w-4 h-4" />
              </button>
            )}
          </div>
        </header>

        {refreshErrors.length > 0 && (
          <div className="px-6 pt-4 max-w-7xl w-full mx-auto">
            <div
              className="vf-card p-4 space-y-1.5 text-xs"
              style={{
                backgroundColor: "var(--vf-negative-soft)",
                borderColor: "var(--vf-negative)",
                color: "var(--vf-negative)",
              }}
            >
              <div className="flex items-center justify-between gap-2 font-semibold text-sm">
                <span className="flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  Import failed for {refreshErrors.length} file{refreshErrors.length > 1 ? "s" : ""} in ./imports
                </span>
                <button
                  onClick={() => setRefreshErrors([])}
                  className="p-1 rounded hover:opacity-75 cursor-pointer"
                  title="Dismiss"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
              {refreshErrors.map((e, idx) => (
                <div key={idx} className="leading-relaxed">
                  <strong>{e.filename}:</strong> {e.error}
                </div>
              ))}
            </div>
          </div>
        )}

        <main className="p-6 max-w-7xl w-full mx-auto flex-1" key={refreshTick}>
          {activeTab === "overview" && (
            <OverviewView
              displayCurrency={displayCurrency}
              regionFilter={regionFilter}
              onNavigate={setActiveTab}
            />
          )}
          {activeTab === "investments" && (
            <InvestmentsView
              displayCurrency={displayCurrency}
              regionFilter={regionFilter}
              onNavigate={setActiveTab}
              currencies={currencies}
            />
          )}
          {activeTab === "accounts" && (
            <AccountsView
              displayCurrency={displayCurrency}
              regionFilter={regionFilter}
              currencies={currencies}
            />
          )}
          {activeTab === "transactions" && (
            <TransactionsView displayCurrency={displayCurrency} regionFilter={regionFilter} />
          )}
          {activeTab === "budgets" && (
            <BudgetsView displayCurrency={displayCurrency} regionFilter={regionFilter} />
          )}
          {activeTab === "cashflow" && (
            <CashFlowView displayCurrency={displayCurrency} regionFilter={regionFilter} />
          )}
          {activeTab === "yoy" && (
            <YearOverYearView displayCurrency={displayCurrency} regionFilter={regionFilter} />
          )}
          {activeTab === "recurring" && <RecurringView displayCurrency={displayCurrency} />}
          {activeTab === "rules" && <RulesView currencies={currencies} />}
          {activeTab === "import" && (
            <ImportView
              currencies={currencies}
              onImported={() => {
                loadCurrencies();
                setRefreshTick((t) => t + 1);
              }}
            />
          )}
          {activeTab === "ai" && <AskAiView displayCurrency={displayCurrency} />}
          {activeTab === "settings" && (
            <SettingsView
              onConfigChanged={() => {
                loadAuth();
                loadCurrencies();
                setRefreshTick((t) => t + 1);
              }}
            />
          )}
        </main>
      </div>
    </div>
  );
}
