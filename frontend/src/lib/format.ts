const DEFAULT_SYMBOLS: Record<string, string> = {
  USD: "$",
  INR: "₹",
  EUR: "€",
  GBP: "£",
  CAD: "CA$",
  AUD: "A$",
  JPY: "¥",
  SGD: "S$",
  AED: "د.إ",
  CHF: "CHF",
  MXN: "MX$",
  NZD: "NZ$",
  HKD: "HK$",
  CNY: "¥",
  SEK: "kr",
  NOK: "kr",
  BRL: "R$",
  ZAR: "R",
  KRW: "₩",
  PHP: "₱",
};

const customCurrencySymbols: Record<string, string> = {};

export function registerCurrencies(
  currencies: Array<{ code: string; name?: string; symbol?: string }>
): void {
  for (const c of currencies) {
    const code = (c.code || "").trim().toUpperCase();
    if (code && c.symbol) {
      customCurrencySymbols[code] = c.symbol;
    }
  }
}

export function getCurrencySymbol(currency: string = "USD"): string {
  const code = (currency || "USD").trim().toUpperCase();
  if (customCurrencySymbols[code]) return customCurrencySymbols[code];
  if (DEFAULT_SYMBOLS[code]) return DEFAULT_SYMBOLS[code];
  try {
    const parts = new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: code,
      currencyDisplay: "narrowSymbol",
    }).formatToParts(0);
    const sym = parts.find((p) => p.type === "currency")?.value;
    if (sym) return sym;
  } catch {
    // non-ISO custom code
  }
  return code;
}

export function formatMoney(
  value: number | string | null | undefined,
  currency: string = "USD",
  options?: { signed?: boolean; compact?: boolean }
): string {
  const curr = (currency || "USD").trim().toUpperCase();
  const num = typeof value === "string" ? parseFloat(value) : Number(value ?? 0);
  if (Number.isNaN(num)) return `${getCurrencySymbol(curr)}0.00`;

  const locale = curr === "INR" ? "en-IN" : "en-US";
  const absVal = Math.abs(num);
  const compact = Boolean(options?.compact && absVal >= 10000);

  let formatted: string;
  const registeredSym = customCurrencySymbols[curr];
  try {
    const nf = new Intl.NumberFormat(locale, {
      style: "currency",
      currency: curr,
      notation: compact ? "compact" : "standard",
      maximumFractionDigits: compact ? 1 : 2,
      minimumFractionDigits: compact ? 0 : 2,
    });
    const parts = nf.formatToParts(absVal);
    const intlCurrPart = parts.find((p) => p.type === "currency")?.value;
    if (registeredSym && registeredSym !== curr && intlCurrPart === curr) {
      const plain = new Intl.NumberFormat(locale, {
        notation: compact ? "compact" : "standard",
        maximumFractionDigits: compact ? 1 : 2,
        minimumFractionDigits: compact ? 0 : 2,
      }).format(absVal);
      formatted = `${registeredSym}${registeredSym.length > 1 ? " " : ""}${plain}`;
    } else {
      formatted = nf.format(absVal);
    }
  } catch {
    const sym = getCurrencySymbol(curr);
    const plain = new Intl.NumberFormat(locale, {
      notation: compact ? "compact" : "standard",
      maximumFractionDigits: compact ? 1 : 2,
      minimumFractionDigits: compact ? 0 : 2,
    }).format(absVal);
    formatted = `${sym}${sym.length > 1 ? " " : ""}${plain}`;
  }

  if (num < 0) return `-${formatted}`;
  if (options?.signed && num > 0) return `+${formatted}`;
  return formatted;
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: d.getFullYear() !== new Date().getFullYear() ? "numeric" : undefined,
  });
}

export function formatFullDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function formatMonthLabel(ym: string): string {
  const [y, m] = ym.split("-").map(Number);
  if (!y || !m) return ym;
  return new Date(y, m - 1, 1).toLocaleDateString("en-US", {
    month: "short",
    year: "numeric",
  });
}

export function currentMonthKey(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function shiftMonthKey(ym: string, delta: number): string {
  const [y0, m0] = ym.split("-").map(Number);
  let y = y0;
  let m = m0 + delta;
  while (m <= 0) {
    m += 12;
    y -= 1;
  }
  while (m > 12) {
    m -= 12;
    y += 1;
  }
  return `${y}-${String(m).padStart(2, "0")}`;
}

export function formatCategoryLabel(
  cat: { name: string; group_name?: string; parent_name?: string | null },
  options?: { includeGroup?: boolean }
): string {
  const base = cat.parent_name ? `${cat.parent_name} › ${cat.name}` : cat.name;
  return options?.includeGroup && cat.group_name ? `${cat.group_name}: ${base}` : base;
}
