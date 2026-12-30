"use client";

import React, { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

export type SortDir = "asc" | "desc";

export interface SortState<K extends string = string> {
  key: K;
  dir: SortDir;
}

export type SortValue = string | number | null | undefined;

export function useTableSort<
  T,
  G extends Record<string, (item: T) => SortValue>,
>(
  items: T[],
  getters: G,
  initial: SortState<Extract<keyof G, string>>
) {
  type K = Extract<keyof G, string>;
  const [sort, setSort] = useState<SortState<K>>(initial);

  function toggleSort(key: K) {
    setSort((prev) =>
      prev.key === key
        ? { key, dir: prev.dir === "asc" ? "desc" : "asc" }
        : { key, dir: "asc" }
    );
  }

  const sorted = useMemo(() => {
    const getter = getters[sort.key];
    if (!getter) return items;
    const mult = sort.dir === "asc" ? 1 : -1;
    return [...items].sort((a, b) => {
      const av = getter(a);
      const bv = getter(b);
      const aEmpty = av === null || av === undefined || av === "";
      const bEmpty = bv === null || bv === undefined || bv === "";
      if (aEmpty && bEmpty) return 0;
      if (aEmpty) return 1;
      if (bEmpty) return -1;
      if (typeof av === "number" && typeof bv === "number") {
        if (Number.isNaN(av) && Number.isNaN(bv)) return 0;
        if (Number.isNaN(av)) return 1;
        if (Number.isNaN(bv)) return -1;
        return (av - bv) * mult;
      }
      return (
        String(av).localeCompare(String(bv), undefined, {
          numeric: true,
          sensitivity: "base",
        }) * mult
      );
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, sort.key, sort.dir]);

  return { sort, toggleSort, sorted, setSort };
}

interface SortableThProps<K extends string> {
  label: string;
  sortKey: K;
  sort: SortState<K>;
  onToggle: (key: K) => void;
  align?: "left" | "right";
  className?: string;
}

export function SortableTh<K extends string>({
  label,
  sortKey,
  sort,
  onToggle,
  align = "left",
  className = "",
}: SortableThProps<K>) {
  const active = sort.key === sortKey;
  return (
    <th className={`${align === "right" ? "text-right" : ""} ${className}`}>
      <button
        type="button"
        onClick={() => onToggle(sortKey)}
        className={`inline-flex items-center gap-1 font-semibold hover:opacity-80 cursor-pointer select-none ${
          align === "right" ? "justify-end" : ""
        }`}
        style={{ color: active ? "var(--vf-brand)" : "inherit" }}
        title={`Sort by ${label}`}
      >
        <span>{label}</span>
        {active ? (
          sort.dir === "asc" ? (
            <ArrowUp className="w-3 h-3 shrink-0" />
          ) : (
            <ArrowDown className="w-3 h-3 shrink-0" />
          )
        ) : (
          <ArrowUpDown className="w-3 h-3 shrink-0 opacity-40" />
        )}
      </button>
    </th>
  );
}
