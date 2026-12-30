export type DisplayCurrency = string;
export type RegionFilter = string;

export interface CurrencyItem {
  code: string;
  name: string;
  symbol: string;
  is_default: boolean;
  latest_rate_from_usd: string | number | null;
  latest_rate_date: string | null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {};
  if (!(init?.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(path, {
    credentials: "include",
    ...init,
    headers: {
      ...headers,
      ...(init?.headers as Record<string, string> | undefined),
    },
  });
  if (!resp.ok) {
    let msg = `Request failed (${resp.status})`;
    try {
      const errData = await resp.json();
      if (errData?.detail) {
        msg = typeof errData.detail === "string" ? errData.detail : JSON.stringify(errData.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  // Auth & Settings
  authStatus: () =>
    request<{ passphrase_enabled: boolean; authenticated: boolean; demo_mode: boolean }>("/api/auth/status"),
  unlock: (passphrase: string) =>
    request<{ authenticated: boolean }>("/api/auth/unlock", {
      method: "POST",
      body: JSON.stringify({ passphrase }),
    }),
  lock: () => request<{ authenticated: boolean }>("/api/auth/lock", { method: "POST" }),
  updatePassphrase: (current_passphrase: string | null, new_passphrase: string | null) =>
    request<{ passphrase_enabled: boolean }>("/api/auth/passphrase", {
      method: "POST",
      body: JSON.stringify({ current_passphrase, new_passphrase }),
    }),
  getConfig: () => request<any>("/api/settings/config"),
  updateConfig: (body: { display_currency?: string; ollama_base_url?: string; ollama_model?: string }) =>
    request<any>("/api/settings/config", { method: "PATCH", body: JSON.stringify(body) }),
  resetDemo: () => request<any>("/api/settings/demo/reset", { method: "POST" }),
  clearDemo: () => request<any>("/api/settings/demo/clear", { method: "POST" }),

  // Analytics & Overview
  getOverview: (displayCurrency: DisplayCurrency, currencyFilter: RegionFilter) =>
    request<any>(
      `/api/analytics/overview?display_currency=${displayCurrency}&currency_filter=${currencyFilter}`
    ),
  getCashFlow: (
    displayCurrency: DisplayCurrency,
    currencyFilter: RegionFilter,
    months = 6,
    targetMonth?: string,
    options?: {
      startDate?: string;
      endDate?: string;
      accountIds?: string[];
      categoryIds?: string[];
    }
  ) => {
    const params = new URLSearchParams({
      display_currency: displayCurrency,
      currency_filter: currencyFilter,
      months: String(months),
    });
    if (targetMonth) params.set("target_month", targetMonth);
    if (options?.startDate) params.set("start_date", options.startDate);
    if (options?.endDate) params.set("end_date", options.endDate);
    if (options?.accountIds && options.accountIds.length > 0) {
      params.set("account_ids", options.accountIds.join(","));
    }
    if (options?.categoryIds && options.categoryIds.length > 0) {
      params.set("category_ids", options.categoryIds.join(","));
    }
    return request<any>(`/api/analytics/cash-flow?${params.toString()}`);
  },
  getYearOverYear: (
    displayCurrency: DisplayCurrency,
    currencyFilter: RegionFilter,
    options?: { startDate?: string; endDate?: string }
  ) => {
    const params = new URLSearchParams({
      display_currency: displayCurrency,
      currency_filter: currencyFilter,
    });
    if (options?.startDate) params.set("start_date", options.startDate);
    if (options?.endDate) params.set("end_date", options.endDate);
    return request<any>(`/api/analytics/year-over-year?${params.toString()}`);
  },
  getInvestments: (
    displayCurrency: DisplayCurrency,
    currencyFilter: RegionFilter,
    months = 6,
    accountId?: string,
    options?: { startDate?: string; endDate?: string }
  ) => {
    const params = new URLSearchParams({
      display_currency: displayCurrency,
      currency_filter: currencyFilter,
      months: String(months),
    });
    if (accountId) params.set("account_id", accountId);
    if (options?.startDate) params.set("start_date", options.startDate);
    if (options?.endDate) params.set("end_date", options.endDate);
    return request<any>(`/api/investments/overview?${params.toString()}`);
  },

  // Institutions & Accounts
  listInstitutions: () => request<any[]>("/api/institutions"),
  createInstitution: (body: any) =>
    request<any>("/api/institutions", { method: "POST", body: JSON.stringify(body) }),
  listTemplates: () => request<any[]>("/api/institutions/templates"),
  saveTemplate: (body: any) =>
    request<any>("/api/institutions/templates", { method: "POST", body: JSON.stringify(body) }),
  deleteTemplate: (id: string) =>
    request<any>(`/api/institutions/templates/${id}`, { method: "DELETE" }),

  listAccounts: (displayCurrency: DisplayCurrency, currencyFilter: RegionFilter) =>
    request<any[]>(
      `/api/accounts?display_currency=${displayCurrency}&currency_filter=${currencyFilter}`
    ),
  getNetWorth: (
    displayCurrency: DisplayCurrency,
    currencyFilter: RegionFilter,
    months = 6,
    options?: { startDate?: string; endDate?: string }
  ) => {
    const params = new URLSearchParams({
      display_currency: displayCurrency,
      currency_filter: currencyFilter,
      months: String(months),
    });
    if (options?.startDate) params.set("start_date", options.startDate);
    if (options?.endDate) params.set("end_date", options.endDate);
    return request<any>(`/api/accounts/net-worth?${params.toString()}`);
  },
  createAccount: (body: any, displayCurrency: DisplayCurrency) =>
    request<any>(`/api/accounts?display_currency=${displayCurrency}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateAccount: (id: string, body: any, displayCurrency: DisplayCurrency) =>
    request<any>(`/api/accounts/${id}?display_currency=${displayCurrency}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  recordSnapshot: (id: string, snapshot_date: string, balance: string, source = "manual") =>
    request<any>(`/api/accounts/${id}/snapshots`, {
      method: "POST",
      body: JSON.stringify({ snapshot_date, balance, source }),
    }),
  listSnapshots: (id: string) => request<any[]>(`/api/accounts/${id}/snapshots`),
  deleteSnapshot: (id: string, snapshotId: string) =>
    request<any>(`/api/accounts/${id}/snapshots/${snapshotId}`, { method: "DELETE" }),
  mergeAccount: (sourceId: string, targetAccountId: string) =>
    request<any>(`/api/accounts/${sourceId}/merge`, {
      method: "POST",
      body: JSON.stringify({ target_account_id: targetAccountId }),
    }),
  deleteAccount: (id: string) => request<any>(`/api/accounts/${id}`, { method: "DELETE" }),

  // Categories
  listCategories: () => request<any[]>("/api/categories"),
  createCategory: (body: any) =>
    request<any>("/api/categories", { method: "POST", body: JSON.stringify(body) }),
  updateCategory: (id: string, body: any) =>
    request<any>(`/api/categories/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteCategory: (id: string) =>
    request<any>(`/api/categories/${id}`, { method: "DELETE" }),

  // Transactions
  listTransactions: (params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== false) qs.set(k, String(v));
    });
    return request<any>(`/api/transactions?${qs.toString()}`);
  },
  createTransaction: (body: any, displayCurrency: DisplayCurrency) =>
    request<any>(`/api/transactions?display_currency=${displayCurrency}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateTransaction: (id: string, body: any, displayCurrency: DisplayCurrency) =>
    request<any>(`/api/transactions/${id}?display_currency=${displayCurrency}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  bulkUpdateTransactions: (body: any) =>
    request<any>("/api/transactions/bulk-update", { method: "POST", body: JSON.stringify(body) }),
  setSplits: (id: string, splits: any[], displayCurrency: DisplayCurrency) =>
    request<any>(`/api/transactions/${id}/splits?display_currency=${displayCurrency}`, {
      method: "PUT",
      body: JSON.stringify(splits),
    }),
  pairTransfers: () => request<any>("/api/transactions/pair-transfers", { method: "POST" }),
  countMatchingMerchant: (merchantName: string, excludeId?: string) => {
    const qs = new URLSearchParams({ merchant_name: merchantName });
    if (excludeId) qs.set("exclude_id", excludeId);
    return request<{ count: number }>(`/api/transactions/merchant-count?${qs.toString()}`);
  },
  learnMerchant: (body: {
    merchant_name: string;
    category_id: string;
    apply_to_existing?: boolean;
    save_rule?: boolean;
    only_uncategorized?: boolean;
  }) => request<any>("/api/transactions/learn-merchant", { method: "POST", body: JSON.stringify(body) }),
  deleteTransaction: (id: string) => request<any>(`/api/transactions/${id}`, { method: "DELETE" }),

  // Budgets
  getBudgets: (month: string, displayCurrency: DisplayCurrency, currencyFilter: RegionFilter) =>
    request<any>(
      `/api/budgets?month=${month}&display_currency=${displayCurrency}&currency_filter=${currencyFilter}`
    ),
  getAnnualBudgets: (
    year: number,
    month: string,
    displayCurrency: DisplayCurrency,
    currencyFilter: RegionFilter
  ) =>
    request<any>(
      `/api/budgets/annual?year=${year}&month=${encodeURIComponent(month)}&display_currency=${displayCurrency}&currency_filter=${currencyFilter}`
    ),
  upsertBudget: (body: any, displayCurrency: DisplayCurrency) =>
    request<any>(`/api/budgets?display_currency=${displayCurrency}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteBudget: (id: string) => request<any>(`/api/budgets/${id}`, { method: "DELETE" }),

  // Rules
  listRules: () => request<any[]>("/api/rules"),
  createRule: (body: any) => request<any>("/api/rules", { method: "POST", body: JSON.stringify(body) }),
  updateRule: (id: string, body: any) =>
    request<any>(`/api/rules/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteRule: (id: string) => request<any>(`/api/rules/${id}`, { method: "DELETE" }),
  previewRule: (conditions: any) =>
    request<any>("/api/rules/preview", { method: "POST", body: JSON.stringify(conditions) }),
  applyAllRules: () => request<any>("/api/rules/apply-all", { method: "POST" }),
  applySingleRule: (id: string) => request<any>(`/api/rules/${id}/apply`, { method: "POST" }),

  // Recurring
  listRecurring: (displayCurrency: DisplayCurrency) =>
    request<any[]>(`/api/recurring?display_currency=${displayCurrency}`),
  detectRecurring: () => request<any>("/api/recurring/detect", { method: "POST" }),
  updateRecurring: (id: string, body: any, displayCurrency: DisplayCurrency) =>
    request<any>(`/api/recurring/${id}?display_currency=${displayCurrency}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  // Imports
  inspectImportHeaders: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{ filename: string; headers: string[] }>("/api/imports/inspect-headers", {
      method: "POST",
      body: fd,
    });
  },
  previewImports: (formData: FormData) =>
    request<any>("/api/imports/preview", { method: "POST", body: formData }),
  commitImports: (formData: FormData) =>
    request<any>("/api/imports/commit", { method: "POST", body: formData }),
  scanWatchedFolder: () => request<any>("/api/imports/watched-folder"),
  ingestWatchedFile: (filename: string, accountId?: string) => {
    const fd = new FormData();
    fd.append("filename", filename);
    if (accountId) fd.append("account_id", accountId);
    return request<any>("/api/imports/watched-folder/ingest", { method: "POST", body: fd });
  },
  fetchWatchedFile: async (filename: string): Promise<File> => {
    const resp = await fetch(
      `/api/imports/watched-folder/file?filename=${encodeURIComponent(filename)}`,
      { credentials: "include" }
    );
    if (!resp.ok) {
      throw new Error(`Unable to load '${filename}' for mapping (${resp.status}).`);
    }
    const blob = await resp.blob();
    return new File([blob], filename, { type: blob.type || "text/csv" });
  },
  ingestAllWatchedFiles: () =>
    request<{ imported: any[]; skipped: number; errors: any[] }>(
      "/api/imports/watched-folder/ingest-all",
      { method: "POST" }
    ),
  listBatches: () => request<any[]>("/api/imports/batches"),
  rollbackBatch: (id: string) => request<any>(`/api/imports/batches/${id}/rollback`, { method: "POST" }),

  // Currencies & FX Rates
  listCurrencies: () => request<CurrencyItem[]>("/api/fx/currencies"),
  upsertCurrency: (body: {
    code: string;
    name?: string;
    symbol?: string;
    rate_from_usd?: string | number | null;
    rate_date?: string | null;
  }) => request<CurrencyItem>("/api/fx/currencies", { method: "PUT", body: JSON.stringify(body) }),
  deleteCurrency: (code: string) =>
    request<{ deleted: boolean }>(`/api/fx/currencies/${encodeURIComponent(code)}`, { method: "DELETE" }),
  listFxRates: () => request<any[]>("/api/fx"),
  upsertFxRate: (body: any) => request<any>("/api/fx", { method: "PUT", body: JSON.stringify(body) }),
  deleteFxRate: (id: string) => request<any>(`/api/fx/${id}`, { method: "DELETE" }),

  // Local Ollama AI
  aiStatus: () => request<any>("/api/ai/status"),
  aiMessages: () => request<any[]>("/api/ai/messages"),
  clearAiMessages: () => request<any>("/api/ai/messages", { method: "DELETE" }),
  aiChat: (message: string, displayCurrency: DisplayCurrency, model?: string) =>
    request<any>("/api/ai/chat", {
      method: "POST",
      body: JSON.stringify({ message, display_currency: displayCurrency, model }),
    }),
  aiAnomalies: (displayCurrency: DisplayCurrency) =>
    request<any>(`/api/ai/anomalies?display_currency=${displayCurrency}`),
  aiCategorySuggestions: () => request<any[]>("/api/ai/category-suggestions"),
  aiCategorizeSuggestions: (limit = 20, useLlm = true, page = 1, signal?: AbortSignal) =>
    request<any>("/api/ai/categorize-suggestions", {
      method: "POST",
      body: JSON.stringify({ limit, page_size: limit, page, use_llm: useLlm }),
      signal,
    }),
  aiCategorizeApply: (
    items: Array<{
      merchant_name: string;
      category_id: string;
      save_rule?: boolean;
      apply_to_all_matching?: boolean;
    }>
  ) =>
    request<any>("/api/ai/categorize-apply", {
      method: "POST",
      body: JSON.stringify({ items }),
    }),
};
