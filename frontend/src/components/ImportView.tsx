"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bookmark,
  CheckCircle2,
  Eye,
  FileSpreadsheet,
  FolderOpen,
  RotateCcw,
  Sliders,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { api, CurrencyItem } from "@/lib/api";
import { formatMoney, formatShortDate } from "@/lib/format";

const ACCOUNT_TYPE_OPTIONS = [
  { value: "checking", label: "Checking" },
  { value: "savings", label: "Savings" },
  { value: "credit", label: "Credit Card" },
  { value: "loan", label: "Loan" },
  { value: "investment", label: "Investment" },
  { value: "asset", label: "Asset" },
];

function isTabularFilename(name: string): boolean {
  const lower = name.toLowerCase();
  return (
    lower.endsWith(".csv") ||
    lower.endsWith(".tsv") ||
    lower.endsWith(".txt") ||
    lower.endsWith(".xlsx") ||
    lower.endsWith(".xlsm")
  );
}

function parseCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let inQuotes = false;
  const delim = line.includes(";") && !line.includes(",") ? ";" : line.includes("\t") && !line.includes(",") ? "\t" : ",";
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === delim && !inQuotes) {
      out.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

async function extractLocalCsvHeaders(file: File): Promise<string[]> {
  try {
    const slice = await file.slice(0, 16384).text();
    const cleaned = slice.replace(/^\uFEFF/, "");
    const lines = cleaned.split(/\r?\n/);
    for (const raw of lines) {
      const trimmed = raw.trim();
      if (!trimmed) continue;
      const cols = parseCsvLine(trimmed).filter(Boolean);
      if (cols.length >= 2) return cols;
    }
  } catch {
    // ignore read errors
  }
  return [];
}

async function extractFileHeaders(file: File): Promise<string[]> {
  const lower = file.name.toLowerCase();
  if (lower.endsWith(".xlsx") || lower.endsWith(".xlsm")) {
    try {
      const res = await api.inspectImportHeaders(file);
      return res.headers || [];
    } catch {
      return [];
    }
  }
  if (lower.endsWith(".csv") || lower.endsWith(".tsv") || lower.endsWith(".txt")) {
    return extractLocalCsvHeaders(file);
  }
  return [];
}

export function ImportView({
  onImported,
  currencies,
}: {
  onImported: () => void;
  currencies?: CurrencyItem[];
}) {
  const currencyOptions: Array<{ code: string; symbol: string }> =
    currencies && currencies.length > 0
      ? currencies
      : [
          { code: "USD", symbol: "$" },
          { code: "INR", symbol: "₹" },
        ];

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [previews, setPreviews] = useState<any[]>([]);
  const [errors, setErrors] = useState<any[]>([]);
  const [localCsvHeaders, setLocalCsvHeaders] = useState<string[]>([]);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [templates, setTemplates] = useState<any[]>([]);
  const [batches, setBatches] = useState<any[]>([]);
  const [watched, setWatched] = useState<any>({ imports_dir: "/data/imports", files: [] });
  const [selectedAccountId, setSelectedAccountId] = useState("");
  const [newAccountName, setNewAccountName] = useState("");
  const [snapshotDate, setSnapshotDate] = useState("");
  const [accountTypeOverrides, setAccountTypeOverrides] = useState<Record<string, string>>({});
  const [accountIdOverrides, setAccountIdOverrides] = useState<Record<string, string>>({});
  const [forcedPreset, setForcedPreset] = useState("auto");
  const [useCustomCsv, setUseCustomCsv] = useState(false);
  const [templateName, setTemplateName] = useState("");
  const [templateMsg, setTemplateMsg] = useState<string | null>(null);
  const [customMap, setCustomMap] = useState({
    date_col: "",
    description_col: "",
    amount_col: "",
    debit_col: "",
    credit_col: "",
    balance_col: "",
    invert_sign: false,
    dayfirst: false,
    currency: "USD",
  });
  const [busy, setBusy] = useState(false);
  const [commitResult, setCommitResult] = useState<any[] | null>(null);

  async function loadMeta() {
    const [accts, batchList, watchData, tplList] = await Promise.all([
      api.listAccounts("USD", "ALL"),
      api.listBatches(),
      api.scanWatchedFolder(),
      api.listTemplates(),
    ]);
    setAccounts(accts);
    setBatches(batchList);
    setWatched(watchData);
    setTemplates(tplList);
  }

  useEffect(() => {
    loadMeta();
  }, []);

  function buildCustomMappingPayload(baseMap?: any) {
    const m = { ...(baseMap || customMap) };
    if (newAccountName.trim()) {
      m.institution_name = newAccountName.trim();
    }
    return m;
  }

  async function handleSaveTemplate() {
    const trimmed = templateName.trim();
    if (!trimmed) return;
    if (!customMap.date_col || !customMap.description_col || (!customMap.amount_col && !customMap.debit_col && !customMap.credit_col)) {
      setTemplateMsg("Select Date, Description, and Amount (or Debit/Credit) columns before saving a template.");
      return;
    }
    try {
      await api.saveTemplate({
        name: trimmed,
        mapping: buildCustomMappingPayload(),
      });
      setTemplateName("");
      setTemplateMsg(`Saved reusable template "${trimmed}". Future files with these columns will auto-match!`);
      await loadMeta();
    } catch (err) {
      setTemplateMsg(err instanceof Error ? err.message : "Unable to save mapping template.");
    }
  }

  function applySavedTemplate(tpl: any) {
    const m = tpl?.mapping || {};
    const nextMap = {
      date_col: m.date_col || "",
      description_col: m.description_col || "",
      amount_col: m.amount_col || "",
      debit_col: m.debit_col || "",
      credit_col: m.credit_col || "",
      balance_col: m.balance_col || "",
      invert_sign: Boolean(m.invert_sign),
      dayfirst: Boolean(m.dayfirst),
      currency: m.currency || "USD",
    };
    setCustomMap(nextMap);
    if (m.institution_name && !newAccountName) {
      setNewAccountName(m.institution_name);
    }
    setTemplateMsg(`Loaded template "${tpl.name}".`);
    if (selectedFiles.length === 1) {
      setUseCustomCsv(true);
      runPreview(selectedFiles, "auto", nextMap);
    }
  }

  async function runPreview(
    files: File[],
    overridePreset?: string,
    overrideMap?: any,
    overrideTypes?: Record<string, string>,
    overrideAccountIds?: Record<string, string>
  ) {
    if (!files.length) return;
    setBusy(true);
    setCommitResult(null);
    setErrors([]);
    try {
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      if (files.length === 1 && selectedAccountId) fd.append("account_id", selectedAccountId);
      if (files.length === 1 && snapshotDate) fd.append("snapshot_date", snapshotDate);
      const typesToSend = overrideTypes ?? accountTypeOverrides;
      if (Object.keys(typesToSend).length > 0) {
        fd.append("account_types_json", JSON.stringify(typesToSend));
      }
      const idsToSend = overrideAccountIds ?? accountIdOverrides;
      if (Object.keys(idsToSend).length > 0) {
        fd.append("account_ids_json", JSON.stringify(idsToSend));
      }
      const presetVal = overridePreset ?? forcedPreset;
      if (files.length === 1 && presetVal && presetVal !== "auto") fd.append("forced_preset", presetVal);
      if (files.length === 1 && (overrideMap || useCustomCsv)) {
        fd.append("custom_mapping_json", JSON.stringify(buildCustomMappingPayload(overrideMap)));
      }
      const res = await api.previewImports(fd);
      const nextPreviews = res.previews || [];
      const nextErrors = res.errors || [];
      setPreviews(nextPreviews);
      setErrors(nextErrors);
      if (nextPreviews.length === 1 && nextPreviews[0].matched_account_id && !selectedAccountId) {
        setSelectedAccountId(nextPreviews[0].matched_account_id);
      }
      if (
        files.length === 1 &&
        nextPreviews.length === 0 &&
        nextErrors.length > 0 &&
        isTabularFilename(files[0].name)
      ) {
        setUseCustomCsv(true);
      }
    } catch (err) {
      setErrors([{ filename: "Upload", error: err instanceof Error ? err.message : "Preview failed" }]);
      if (files.length === 1 && isTabularFilename(files[0].name)) {
        setUseCustomCsv(true);
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleCommit() {
    if (!selectedFiles.length) return;
    setBusy(true);
    setErrors([]);
    try {
      const fd = new FormData();
      selectedFiles.forEach((f) => fd.append("files", f));
      if (selectedFiles.length === 1 && selectedAccountId) fd.append("account_id", selectedAccountId);
      if (selectedFiles.length === 1 && !selectedAccountId && newAccountName.trim()) {
        fd.append("create_account_name", newAccountName.trim());
      }
      if (selectedFiles.length === 1 && snapshotDate) fd.append("snapshot_date", snapshotDate);
      if (Object.keys(accountTypeOverrides).length > 0) {
        fd.append("account_types_json", JSON.stringify(accountTypeOverrides));
      }
      if (Object.keys(accountIdOverrides).length > 0) {
        fd.append("account_ids_json", JSON.stringify(accountIdOverrides));
      }
      if (selectedFiles.length === 1 && forcedPreset !== "auto") fd.append("forced_preset", forcedPreset);
      if (selectedFiles.length === 1 && useCustomCsv) {
        fd.append("custom_mapping_json", JSON.stringify(buildCustomMappingPayload()));
      }
      const res = await api.commitImports(fd);
      setCommitResult(res.results || []);
      setErrors(res.errors || []);
      setSelectedFiles([]);
      setPreviews([]);
      setLocalCsvHeaders([]);
      setNewAccountName("");
      setForcedPreset("auto");
      setAccountTypeOverrides({});
      setAccountIdOverrides({});
      setTemplateMsg(null);
      await loadMeta();
      onImported();
    } catch (err) {
      setErrors([
        {
          filename: selectedFiles.map((f) => f.name).join(", "),
          error: err instanceof Error ? err.message : "Import failed.",
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  async function handleFilesChosen(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    await loadFilesForPreview(Array.from(fileList));
  }

  async function loadFilesForPreview(arr: File[]) {
    if (!arr.length) return;
    setSelectedFiles(arr);
    setSelectedAccountId("");
    setNewAccountName("");
    setSnapshotDate("");
    setAccountTypeOverrides({});
    setAccountIdOverrides({});
    setForcedPreset("auto");
    setUseCustomCsv(false);
    setTemplateMsg(null);
    setLocalCsvHeaders([]);
    if (arr.length === 1 && isTabularFilename(arr[0].name)) {
      const headers = await extractFileHeaders(arr[0]);
      setLocalCsvHeaders(headers);
    }
    await runPreview(arr, "auto", undefined, {}, {});
  }

  async function handlePreviewWatchedFile(filename: string) {
    setBusy(true);
    setErrors([]);
    try {
      const watchedFile = await api.fetchWatchedFile(filename);
      await loadFilesForPreview([watchedFile]);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setErrors([
        {
          filename,
          error: err instanceof Error ? err.message : `Failed to preview ${filename}.`,
        },
      ]);
      setBusy(false);
    }
  }

  const singleHeaders: string[] =
    previews.length === 1 && previews[0].csv_headers?.length > 0
      ? previews[0].csv_headers
      : selectedFiles.length === 1
      ? localCsvHeaders
      : [];

  const showSingleFileControls =
    selectedFiles.length === 1 && (previews.length === 1 || errors.length > 0);

  return (
    <div className="space-y-6">
      {/* Multi-Bank Drop Zone */}
      <div
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          handleFilesChosen(e.dataTransfer.files);
        }}
        className="vf-card p-8 text-center border-dashed border-2 transition-colors"
        style={{ borderColor: "var(--vf-border-strong)" }}
      >
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept=".csv,.tsv,.xlsx,.xlsm,.ofx,.qfx,.pdf"
          className="hidden"
          onChange={(e) => handleFilesChosen(e.target.files)}
        />
        <div
          className="w-12 h-12 rounded-2xl mx-auto mb-3 flex items-center justify-center"
          style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}
        >
          <Upload className="w-6 h-6" />
        </div>
        <h2 className="text-base font-semibold tracking-tight">
          Drop statements from any bank — CSV, Excel, OFX/QFX, or PDF
        </h2>
        <p className="text-xs max-w-2xl mx-auto mt-1.5 mb-5" style={{ color: "var(--vf-ink-muted)" }}>
          Works universally with any bank using auto-detected CSV/Excel/PDF parsing and saved mapping templates, plus specialized presets for Chase, Amex, Capital One, Discover, Marcus, Wealthfront, Fidelity (Activity/Positions CSV &amp; Consolidated PDF), and IDFC First. 100% parsed locally inside Docker.
        </p>
        <button
          onClick={() => fileInputRef.current?.click()}
          disabled={busy}
          className="vf-btn-primary"
        >
          <FileSpreadsheet className="w-4 h-4" />
          {busy ? "Analyzing files..." : "Choose Statement Files"}
        </button>
      </div>

      {/* Commit Success Banner */}
      {commitResult && commitResult.length > 0 && (
        <div
          className="vf-card p-5 space-y-2.5"
          style={{ backgroundColor: "var(--vf-positive-soft)", borderColor: "var(--vf-positive)" }}
        >
          <div className="flex items-center gap-2 font-semibold text-sm" style={{ color: "var(--vf-positive)" }}>
            <CheckCircle2 className="w-4 h-4" /> Imported {commitResult.length} statement(s)
          </div>
          {commitResult.map((r) => (
            <div key={r.batch_id} className="space-y-1.5">
              <div className="text-xs flex flex-wrap gap-3 tabular-nums">
                <strong>{r.filename}</strong>
                <span>→ {r.account_name}</span>
                {r.account_type && !(r.accounts_imported?.length > 1) && (
                  <span className="capitalize">({r.account_type})</span>
                )}
                <span>+{r.rows_imported} new</span>
                <span>{r.rows_skipped_duplicate} duplicate(s) skipped</span>
                {r.holdings_imported > 0 && <span>{r.holdings_imported} holding(s) saved</span>}
                {r.transfers_paired > 0 && <span>{r.transfers_paired} transfer(s) paired</span>}
                {r.balance_extracted && <span>Total balance: {r.balance_extracted}</span>}
              </div>
              {r.accounts_imported?.length > 1 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 pt-1">
                  {r.accounts_imported.map((acct: any) => (
                    <div
                      key={acct.account_id}
                      className="rounded-lg border px-3 py-2 text-xs tabular-nums"
                      style={{
                        borderColor: "var(--vf-border)",
                        backgroundColor: "var(--vf-surface)",
                      }}
                    >
                      <div className="font-semibold truncate">
                        {acct.account_name}
                        {acct.account_mask ? ` (••••${acct.account_mask})` : ""}
                      </div>
                      <div className="flex flex-wrap gap-2 mt-0.5 text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                        <span>{formatMoney(acct.balance, "USD")}</span>
                        <span>· {acct.holdings_imported ?? 0} holdings</span>
                        <span>· {acct.transactions_imported ?? 0} txns</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Parse / Import Errors */}
      {errors.length > 0 && (
        <div
          className="vf-card p-5 space-y-2 text-xs"
          style={{
            backgroundColor: "var(--vf-negative-soft)",
            borderColor: "var(--vf-negative)",
            color: "var(--vf-negative)",
          }}
        >
          <div className="flex items-center justify-between gap-2 font-semibold text-sm">
            <span className="flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              Import Failed ({errors.length} file{errors.length > 1 ? "s" : ""})
            </span>
            <button
              onClick={() => setErrors([])}
              className="p-1 rounded hover:opacity-75 cursor-pointer"
              title="Dismiss error"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          {errors.map((e, i) => (
            <div key={i} className="leading-relaxed">
              <strong>{e.filename}:</strong> {e.error}
            </div>
          ))}
        </div>
      )}

      {/* Single-file target account, parser preset & custom CSV mapper (shown even when auto-detect fails) */}
      {showSingleFileControls && (
        <div className="vf-card p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold">
                Statement Mapping &amp; Parser Options
              </h3>
              <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                {selectedFiles[0].name}
                {previews.length === 0 ? " — choose a bank preset or map CSV columns below, then click Re-preview." : ""}
              </p>
            </div>
            {previews.length === 0 && (
              <button
                type="button"
                onClick={() => {
                  setSelectedFiles([]);
                  setPreviews([]);
                  setErrors([]);
                  setLocalCsvHeaders([]);
                  setForcedPreset("auto");
                  setUseCustomCsv(false);
                }}
                className="vf-btn-secondary text-xs"
              >
                Clear File
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">Target Account</label>
              <select
                className="vf-input w-full text-xs"
                value={selectedAccountId}
                onChange={(e) => {
                  setSelectedAccountId(e.target.value);
                  runPreview(selectedFiles);
                }}
              >
                <option value="">Auto-match or create new account</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({a.currency})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Snapshot Date (optional)</label>
              <input
                type="date"
                className="vf-input w-full text-xs"
                value={snapshotDate}
                onChange={(e) => setSnapshotDate(e.target.value)}
                title="Override statement date (helpful for historical Fidelity Positions CSVs)"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Parser Preset</label>
              <select
                className="vf-input w-full text-xs"
                value={forcedPreset}
                onChange={(e) => {
                  setForcedPreset(e.target.value);
                  runPreview(selectedFiles, e.target.value);
                }}
              >
                <option value="auto">Auto-detect (All Banks &amp; Generic)</option>
                <option value="generic">Universal Generic Parser (Any Bank CSV/Excel/PDF)</option>
                {templates.length > 0 && (
                  <optgroup label="Saved Mapping Templates">
                    {templates.map((t) => (
                      <option key={t.id} value={`template:${t.id}`}>
                        Template: {t.name}
                      </option>
                    ))}
                  </optgroup>
                )}
                <optgroup label="Specialized Bank Presets">
                  <option value="chase">Chase (CSV/PDF)</option>
                  <option value="amex">American Express (CSV/XLSX/PDF)</option>
                  <option value="capital_one">Capital One (CSV/PDF)</option>
                  <option value="discover">Discover (CSV/PDF)</option>
                  <option value="marcus">Marcus (CSV/PDF)</option>
                  <option value="wealthfront">Wealthfront (CSV/PDF)</option>
                  <option value="fidelity">Fidelity (CSV &amp; Consolidated PDF)</option>
                  <option value="idfc_first">IDFC First India (XLSX/CSV/PDF)</option>
                  <option value="ofx_qfx">OFX / QFX</option>
                </optgroup>
              </select>
            </div>
            {singleHeaders.length > 0 && (
              <div className="flex items-end">
                <button
                  type="button"
                  onClick={() => setUseCustomCsv((v) => !v)}
                  className="vf-btn-secondary text-xs w-full"
                >
                  <Sliders className="w-3.5 h-3.5" />
                  {useCustomCsv ? "Hide Column Mapper" : "Custom CSV / Excel Mapper"}
                </button>
              </div>
            )}
          </div>

          {useCustomCsv && singleHeaders.length > 0 && (
            <div className="space-y-3 pt-2 border-t" style={{ borderColor: "var(--vf-border)" }}>
              {/* Saved Mapping Templates Bar */}
              {templates.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-medium flex items-center gap-1" style={{ color: "var(--vf-ink-muted)" }}>
                    <Bookmark className="w-3.5 h-3.5" /> Saved Templates:
                  </span>
                  {templates.map((tpl) => (
                    <div
                      key={tpl.id}
                      className="inline-flex items-center gap-1 rounded-lg border px-2 py-1"
                      style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
                    >
                      <button
                        type="button"
                        onClick={() => applySavedTemplate(tpl)}
                        className="font-medium hover:underline cursor-pointer"
                      >
                        {tpl.name}
                      </button>
                      <button
                        type="button"
                        title={`Delete template "${tpl.name}"`}
                        onClick={async () => {
                          await api.deleteTemplate(tpl.id);
                          await loadMeta();
                        }}
                        className="p-0.5 hover:opacity-75 cursor-pointer"
                        style={{ color: "var(--vf-ink-muted)" }}
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {!selectedAccountId && (
                  <div className="md:col-span-2">
                    <label className="block text-[11px] font-medium mb-1">New Account Name (optional)</label>
                    <input
                      className="vf-input w-full text-xs"
                      placeholder="e.g. HDFC Savings, Revolut EUR, or BoA Checking"
                      value={newAccountName}
                      onChange={(e) => setNewAccountName(e.target.value)}
                    />
                  </div>
                )}
                <div>
                  <label className="block text-[11px] font-medium mb-1">Statement Currency</label>
                  <select
                    className="vf-input w-full text-xs"
                    value={customMap.currency}
                    onChange={(e) => setCustomMap({ ...customMap, currency: e.target.value })}
                  >
                    {currencyOptions.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} ({c.symbol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
              {[
                ["date_col", "Date Column"],
                ["description_col", "Description Column"],
                ["amount_col", "Amount Column (signed)"],
                ["debit_col", "Or Debit Column"],
                ["credit_col", "Or Credit Column"],
                ["balance_col", "Optional Balance"],
              ].map(([key, label]) => (
                <div key={key}>
                  <label className="block text-[11px] mb-1">{label}</label>
                  <select
                    className="vf-input w-full text-xs"
                    value={(customMap as any)[key]}
                    onChange={(e) => setCustomMap({ ...customMap, [key]: e.target.value })}
                  >
                    <option value="">—</option>
                    {singleHeaders.map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
              <div className="flex flex-col justify-end gap-1.5 text-xs">
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={customMap.invert_sign}
                    onChange={(e) => setCustomMap({ ...customMap, invert_sign: e.target.checked })}
                  />
                  Invert amount sign
                </label>
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={customMap.dayfirst}
                    onChange={(e) => setCustomMap({ ...customMap, dayfirst: e.target.checked })}
                  />
                  DD/MM/YYYY dates
                </label>
              </div>
              <div className="flex items-end">
                <button
                  type="button"
                  onClick={() => runPreview(selectedFiles, "auto", customMap)}
                  className="vf-btn-primary text-xs w-full"
                >
                  Re-preview Mapping
                </button>
              </div>
              </div>

              {/* Save as Reusable Template */}
              <div
                className="flex flex-wrap items-center gap-2 pt-2 border-t text-xs"
                style={{ borderColor: "var(--vf-border)" }}
              >
                <input
                  className="vf-input text-xs flex-1 min-w-[200px]"
                  placeholder="Save this mapping as a reusable template (e.g. HDFC Savings XLSX)"
                  value={templateName}
                  onChange={(e) => setTemplateName(e.target.value)}
                />
                <button
                  type="button"
                  onClick={handleSaveTemplate}
                  disabled={!templateName.trim()}
                  className="vf-btn-secondary text-xs disabled:opacity-40"
                >
                  <Bookmark className="w-3.5 h-3.5" /> Save Template
                </button>
              </div>
              {templateMsg && (
                <div className="text-[11px]" style={{ color: "var(--vf-brand)" }}>
                  {templateMsg}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Preview Panel */}
      {previews.length > 0 && (
        <div className="vf-card p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-semibold">Import Preview ({previews.length} file{previews.length > 1 ? "s" : ""})</h3>
              <p className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                Review detected banks, duplicates, and extracted balances before committing to PostgreSQL.
              </p>
            </div>
            <div className="flex gap-2">
              <button
                onClick={() => {
                  setSelectedFiles([]);
                  setPreviews([]);
                  setLocalCsvHeaders([]);
                  setNewAccountName("");
                  setAccountIdOverrides({});
                  setForcedPreset("auto");
                }}
                className="vf-btn-secondary text-xs"
              >
                Cancel
              </button>
              <button onClick={handleCommit} disabled={busy} className="vf-btn-primary text-xs">
                <CheckCircle2 className="w-4 h-4" />
                {busy ? "Importing..." : "Confirm & Import All"}
              </button>
            </div>
          </div>

          {/* Individual File Previews */}
          {previews.map((p) => {
            const currentType = accountTypeOverrides[p.filename] || p.account_type_hint || "checking";
            const isOverridden = Boolean(accountTypeOverrides[p.filename]);
            const selectedTargetId = accountIdOverrides[p.filename] || "";
            return (
            <div key={p.filename} className="border rounded-xl p-4 space-y-3" style={{ borderColor: "var(--vf-border)" }}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-semibold text-sm flex flex-wrap items-center gap-2">
                    <span>{p.filename}</span>
                    {p.account_mask && (
                      <span
                        className="vf-badge text-[10px] tabular-nums"
                        style={{ backgroundColor: "var(--vf-surface-subtle)", color: "var(--vf-ink-secondary)" }}
                      >
                        ••••{p.account_mask}
                      </span>
                    )}
                  </div>
                  <div className="text-xs" style={{ color: "var(--vf-ink-muted)" }}>
                    Detected: <strong>{p.institution_name}</strong> ({p.parser_used}, {Math.round(p.confidence * 100)}%) · Target:{" "}
                    <strong>{p.matched_account_name || "Will auto-create account"}</strong>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
                  {previews.length > 1 && (
                    <div className="flex items-center gap-1.5">
                      <span className="text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                        Account:
                      </span>
                      <select
                        aria-label={`Target account for ${p.filename}`}
                        className="vf-input text-xs py-1 px-2 max-w-[200px]"
                        value={selectedTargetId}
                        onChange={(e) => {
                          const nextIds = { ...accountIdOverrides };
                          if (e.target.value) {
                            nextIds[p.filename] = e.target.value;
                          } else {
                            delete nextIds[p.filename];
                          }
                          setAccountIdOverrides(nextIds);
                          runPreview(selectedFiles, undefined, undefined, undefined, nextIds);
                        }}
                      >
                        <option value="">
                          {p.matched_account_name ? `Auto: ${p.matched_account_name}` : "Auto-create new"}
                        </option>
                        {accounts.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.name} ({a.currency}{a.mask_last4 ? ` · ••••${a.mask_last4}` : ""})
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                  <div className="flex items-center gap-1.5">
                    <span className="text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                      {isOverridden ? "Type:" : "Auto:"}
                    </span>
                    <select
                      aria-label={`Account type for ${p.filename}`}
                      className="vf-input text-xs py-1 px-2"
                      value={currentType}
                      onChange={(e) => {
                        const next = { ...accountTypeOverrides, [p.filename]: e.target.value };
                        setAccountTypeOverrides(next);
                        runPreview(selectedFiles, undefined, undefined, next);
                      }}
                    >
                      {ACCOUNT_TYPE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {p.holdings_count > 0 && (
                    <span className="vf-badge" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
                      {p.holdings_count} holding(s)
                    </span>
                  )}
                  <span className="vf-badge" style={{ backgroundColor: "var(--vf-positive-soft)", color: "var(--vf-positive)" }}>
                    +{p.rows_new} new
                  </span>
                  <span className="vf-badge" style={{ backgroundColor: "var(--vf-surface-subtle)", color: "var(--vf-ink-muted)" }}>
                    {p.rows_duplicate} duplicate(s)
                  </span>
                  {p.ending_balance && (
                    <span className="vf-badge" style={{ backgroundColor: "var(--vf-brand-soft)", color: "var(--vf-brand)" }}>
                      Balance: {formatMoney(p.ending_balance, p.currency)}
                    </span>
                  )}
                </div>
              </div>

              {p.warnings?.length > 0 && (
                <div className="text-[11px] space-y-0.5" style={{ color: "var(--vf-ink-muted)" }}>
                  {p.warnings.map((w: string, i: number) => (
                    <div key={i}>• {w}</div>
                  ))}
                </div>
              )}

              {p.detected_accounts?.length > 1 && (
                <div className="space-y-2">
                  <div className="text-xs font-semibold">
                    Detected Accounts ({p.detected_accounts.length})
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                    {p.detected_accounts.map((acct: any) => (
                      <div
                        key={acct.account_mask}
                        className="rounded-lg border px-3 py-2 text-xs tabular-nums"
                        style={{
                          borderColor: "var(--vf-border)",
                          backgroundColor: "var(--vf-surface-subtle)",
                        }}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold truncate">{acct.account_name}</span>
                          <span
                            className="vf-badge text-[10px] shrink-0"
                            style={{ backgroundColor: "var(--vf-surface)", color: "var(--vf-ink-secondary)" }}
                          >
                            ••••{acct.account_mask}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 mt-1 text-[11px]" style={{ color: "var(--vf-ink-muted)" }}>
                          {acct.ending_balance && (
                            <span className="font-medium" style={{ color: "var(--vf-ink)" }}>
                              {formatMoney(acct.ending_balance, acct.currency || p.currency)}
                            </span>
                          )}
                          <span>· {acct.holdings_count ?? 0} holdings</span>
                          <span>· {acct.transactions_count ?? 0} txns</span>
                        </div>
                        <div className="text-[10px] mt-0.5 truncate" style={{ color: "var(--vf-ink-muted)" }}>
                          {acct.matched_account_name
                            ? `Matches: ${acct.matched_account_name}`
                            : "Will create new account"}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {p.sample_holdings?.length > 0 && (() => {
                const hasMultiAcct = p.sample_holdings.some((h: any) => h.account_mask || h.account_name);
                return (
                <div className="overflow-x-auto max-h-64 overflow-y-auto">
                  <table className="vf-table w-full text-xs">
                    <thead>
                      <tr>
                        {hasMultiAcct && <th>Account</th>}
                        <th>Symbol</th>
                        <th>Description</th>
                        <th>Asset Class</th>
                        <th className="text-right">Shares</th>
                        <th className="text-right">Cost Basis</th>
                        <th className="text-right">Current Value</th>
                      </tr>
                    </thead>
                    <tbody>
                      {p.sample_holdings.map((h: any, idx: number) => (
                        <tr key={idx}>
                          {hasMultiAcct && (
                            <td className="whitespace-nowrap" style={{ color: "var(--vf-ink-secondary)" }}>
                              {h.account_name || "Fidelity"}
                              {h.account_mask ? ` (••••${h.account_mask})` : ""}
                            </td>
                          )}
                          <td className="font-semibold">{h.symbol}</td>
                          <td className="truncate max-w-[220px]" style={{ color: "var(--vf-ink-muted)" }}>
                            {h.description}
                          </td>
                          <td>{h.asset_class}</td>
                          <td className="text-right tabular-nums">{h.quantity ?? "—"}</td>
                          <td className="text-right tabular-nums">
                            {h.cost_basis ? formatMoney(h.cost_basis, p.currency) : "—"}
                          </td>
                          <td className="text-right tabular-nums font-medium">
                            {formatMoney(h.current_value, p.currency)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                );
              })()}

              {p.sample_transactions?.length > 0 && (() => {
                const hasMultiTxAcct = p.sample_transactions.some((t: any) => t.account_mask || t.account_name);
                return (
                <div className="overflow-x-auto max-h-56 overflow-y-auto">
                  <table className="vf-table w-full text-xs">
                    <thead>
                      <tr>
                        <th>Date</th>
                        {hasMultiTxAcct && <th>Account</th>}
                        <th>Merchant</th>
                        <th>Raw Description</th>
                        <th>Status</th>
                        <th className="text-right">Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {p.sample_transactions.slice(0, 15).map((t: any, idx: number) => (
                        <tr key={idx}>
                          <td className="tabular-nums whitespace-nowrap">{formatShortDate(t.posted_date)}</td>
                          {hasMultiTxAcct && (
                            <td className="whitespace-nowrap" style={{ color: "var(--vf-ink-secondary)" }}>
                              {t.account_name || p.institution_name}
                              {t.account_mask ? ` (••••${t.account_mask})` : ""}
                            </td>
                          )}
                          <td className="font-medium">{t.merchant_name}</td>
                          <td className="truncate max-w-[240px]" style={{ color: "var(--vf-ink-muted)" }}>
                            {t.raw_description}
                          </td>
                          <td>
                            {t.is_duplicate ? (
                              <span style={{ color: "var(--vf-ink-muted)" }}>Skip (dup)</span>
                            ) : (
                              <span style={{ color: "var(--vf-positive)" }}>New</span>
                            )}
                          </td>
                          <td className="text-right tabular-nums font-medium">
                            {formatMoney(t.amount, t.currency)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                );
              })()}
            </div>
            );
          })}
        </div>
      )}

      {/* Watched Folder & Batch History */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="vf-card p-6">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <FolderOpen className="w-4 h-4" style={{ color: "var(--vf-brand)" }} />
              <h3 className="text-base font-semibold">Watched Local Folder</h3>
            </div>
            <div className="flex items-center gap-2">
              {watched.files.some((f: any) => !f.already_imported) && (
                <button
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    setErrors([]);
                    setCommitResult(null);
                    try {
                      const res = await api.ingestAllWatchedFiles();
                      if (res.imported?.length) setCommitResult(res.imported);
                      if (res.errors?.length) setErrors(res.errors);
                      await loadMeta();
                      onImported();
                    } catch (err) {
                      setErrors([
                        {
                          filename: "./imports",
                          error: err instanceof Error ? err.message : "Failed to import watched folder files.",
                        },
                      ]);
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="vf-btn-primary text-xs py-1 px-2.5"
                >
                  Import All New
                </button>
              )}
              <button onClick={loadMeta} className="vf-btn-secondary text-xs py-1 px-2.5">
                Refresh
              </button>
            </div>
          </div>
          <p className="text-xs mb-4" style={{ color: "var(--vf-ink-muted)" }}>
            Drop bank exports into <code>./imports</code> on your laptop (mounted to <code>{watched.imports_dir}</code>) for one-click ingestion, or click <strong>Preview</strong> to inspect detected accounts first.
          </p>
          <div className="space-y-2 max-h-[32rem] overflow-y-auto pr-1">
            {watched.files.map((f: any) => (
              <div key={f.filename} className="flex items-center justify-between text-xs py-2 border-b" style={{ borderColor: "var(--vf-border)" }}>
                <div className="min-w-0 pr-2">
                  <div className="font-medium truncate">{f.filename}</div>
                  <div style={{ color: "var(--vf-ink-muted)" }}>{(f.size_bytes / 1024).toFixed(1)} KB</div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handlePreviewWatchedFile(f.filename)}
                    className="vf-btn-secondary text-xs py-1 px-2"
                    title="Inspect detected accounts, holdings, and transactions before importing"
                  >
                    <Eye className="w-3.5 h-3.5" />
                    Preview
                  </button>
                  {f.already_imported ? (
                    <span className="vf-badge" style={{ backgroundColor: "var(--vf-surface-subtle)", color: "var(--vf-ink-muted)" }}>
                      Already imported
                    </span>
                  ) : (
                    <button
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        setErrors([]);
                        setCommitResult(null);
                        try {
                          const res = await api.ingestWatchedFile(f.filename);
                          setCommitResult([res]);
                          await loadMeta();
                          onImported();
                        } catch (err) {
                          setErrors([
                            {
                              filename: f.filename,
                              error: err instanceof Error ? err.message : `Failed to import ${f.filename}.`,
                            },
                          ]);
                          try {
                            const watchedFile = await api.fetchWatchedFile(f.filename);
                            setSelectedFiles([watchedFile]);
                            setPreviews([]);
                            setSelectedAccountId("");
                            setSnapshotDate("");
                            setAccountTypeOverrides({});
                            setForcedPreset("auto");
                            if (isTabularFilename(f.filename)) {
                              const headers = await extractFileHeaders(watchedFile);
                              setLocalCsvHeaders(headers);
                              setUseCustomCsv(true);
                            } else {
                              setLocalCsvHeaders([]);
                              setUseCustomCsv(false);
                            }
                            window.scrollTo({ top: 0, behavior: "smooth" });
                          } catch {
                            // keep original import error visible
                          }
                        } finally {
                          setBusy(false);
                        }
                      }}
                      className="vf-btn-primary text-xs py-1 px-2.5"
                    >
                      Import Now
                    </button>
                  )}
                </div>
              </div>
            ))}
            {watched.files.length === 0 && (
              <p className="text-xs py-4 text-center" style={{ color: "var(--vf-ink-muted)" }}>
                No statement files currently waiting in <code>./imports</code>.
              </p>
            )}
          </div>
        </div>

        <div className="vf-card p-6">
          <h3 className="text-base font-semibold mb-3">Import Batch History</h3>
          <div className="space-y-2.5 max-h-[32rem] overflow-y-auto pr-1">
            {batches.map((b) => (
              <div key={b.id} className="flex items-center justify-between gap-2 text-xs py-2 border-b" style={{ borderColor: "var(--vf-border)" }}>
                <div className="min-w-0">
                  <div className="font-medium truncate">{b.filename}</div>
                  <div style={{ color: "var(--vf-ink-muted)" }}>
                    {b.account_name || "—"} · +{b.rows_imported} imported ({b.rows_skipped_duplicate} skipped) · {formatShortDate(b.imported_at)}
                  </div>
                </div>
                {b.status === "committed" ? (
                  <button
                    onClick={async () => {
                      await api.rollbackBatch(b.id);
                      await loadMeta();
                      onImported();
                    }}
                    className="vf-btn-secondary text-xs py-1 px-2.5 shrink-0"
                  >
                    <RotateCcw className="w-3 h-3" /> Rollback
                  </button>
                ) : (
                  <span className="vf-badge" style={{ backgroundColor: "var(--vf-surface-subtle)", color: "var(--vf-ink-muted)" }}>
                    Rolled back
                  </span>
                )}
              </div>
            ))}
            {batches.length === 0 && (
              <p className="text-xs py-4 text-center" style={{ color: "var(--vf-ink-muted)" }}>
                No manual statement imports yet.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
