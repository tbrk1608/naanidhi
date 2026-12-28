export function formatMoney(
  value: number | string | null | undefined,
  currency: string = "USD",
  options?: { signed?: boolean; compact?: boolean }
): string {
  const num = typeof value === "string" ? parseFloat(value) : Number(value ?? 0);
  if (Number.isNaN(num)) return currency === "INR" ? "₹0.00" : "$0.00";

  const curr = (currency || "USD").toUpperCase();
  const locale = curr === "INR" ? "en-IN" : "en-US";
  const absVal = Math.abs(num);

  const formatted = new Intl.NumberFormat(locale, {
    style: "currency",
    currency: curr,
    notation: options?.compact && absVal >= 10000 ? "compact" : "standard",
    maximumFractionDigits: options?.compact && absVal >= 10000 ? 1 : 2,
    minimumFractionDigits: options?.compact && absVal >= 10000 ? 0 : 2,
  }).format(absVal);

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

