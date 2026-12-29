"use client";

import React from "react";
import { Calendar } from "lucide-react";

export interface DateRangeValue {
  label: string;
  months: number;
  startDate: string;
  endDate: string;
}

export interface RangePreset {
  label: string;
  months: number;
}

function isoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function presetToDates(label: string, months: number): { startDate: string; endDate: string } {
  const today = new Date();
  if (label === "ALL" || months === 0) {
    return { startDate: "", endDate: "" };
  }
  if (label === "YTD") {
    return { startDate: `${today.getFullYear()}-01-01`, endDate: isoDate(today) };
  }
  const start = new Date(today.getFullYear(), today.getMonth() - Math.max(1, months) + 1, 1);
  return { startDate: isoDate(start), endDate: isoDate(today) };
}

interface DateRangeControlProps {
  presets: RangePreset[];
  value: DateRangeValue;
  onChange: (next: DateRangeValue) => void;
  variant?: "buttons" | "segmented";
}

export function DateRangeControl({
  presets,
  value,
  onChange,
  variant = "segmented",
}: DateRangeControlProps) {
  const isCustom = value.label === "Custom";

  function handlePresetClick(opt: RangePreset) {
    onChange({
      label: opt.label,
      months: opt.months,
      startDate: "",
      endDate: "",
    });
  }

  function handleCustomToggle() {
    if (isCustom) return;
    const defaults = presetToDates(value.label, value.months);
    const today = isoDate(new Date());
    const fallbackStart = new Date();
    fallbackStart.setMonth(fallbackStart.getMonth() - 5);
    fallbackStart.setDate(1);
    onChange({
      label: "Custom",
      months: value.months,
      startDate: value.startDate || defaults.startDate || isoDate(fallbackStart),
      endDate: value.endDate || defaults.endDate || today,
    });
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      {variant === "segmented" ? (
        <div
          className="inline-flex flex-wrap rounded-lg p-0.5 text-xs border"
          style={{ borderColor: "var(--vf-border)", backgroundColor: "var(--vf-surface-subtle)" }}
        >
          {presets.map((opt) => (
            <button
              key={opt.label}
              type="button"
              onClick={() => handlePresetClick(opt)}
              className="px-2.5 py-1.5 rounded-md font-medium transition cursor-pointer"
              style={{
                backgroundColor: value.label === opt.label ? "var(--vf-surface)" : "transparent",
                color: value.label === opt.label ? "var(--vf-ink)" : "var(--vf-ink-muted)",
              }}
            >
              {opt.label}
            </button>
          ))}
          <button
            type="button"
            onClick={handleCustomToggle}
            className="px-2.5 py-1.5 rounded-md font-medium transition cursor-pointer inline-flex items-center gap-1"
            style={{
              backgroundColor: isCustom ? "var(--vf-surface)" : "transparent",
              color: isCustom ? "var(--vf-ink)" : "var(--vf-ink-muted)",
            }}
          >
            <Calendar className="w-3 h-3" />
            Custom
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-1.5">
          {presets.map((opt) => (
            <button
              key={opt.label}
              type="button"
              onClick={() => handlePresetClick(opt)}
              className={
                value.label === opt.label
                  ? "vf-btn-primary text-xs py-1.5 px-3"
                  : "vf-btn-secondary text-xs py-1.5 px-3"
              }
            >
              {opt.label}
            </button>
          ))}
          <button
            type="button"
            onClick={handleCustomToggle}
            className={
              isCustom
                ? "vf-btn-primary text-xs py-1.5 px-3"
                : "vf-btn-secondary text-xs py-1.5 px-3"
            }
          >
            <Calendar className="w-3 h-3" />
            Custom
          </button>
        </div>
      )}

      {isCustom && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <input
            type="date"
            aria-label="Start date"
            className="vf-input text-xs py-1 px-2"
            value={value.startDate}
            onChange={(e) =>
              onChange({
                ...value,
                label: "Custom",
                startDate: e.target.value,
              })
            }
          />
          <span style={{ color: "var(--vf-ink-muted)" }}>to</span>
          <input
            type="date"
            aria-label="End date"
            className="vf-input text-xs py-1 px-2"
            value={value.endDate}
            onChange={(e) =>
              onChange({
                ...value,
                label: "Custom",
                endDate: e.target.value,
              })
            }
          />
        </div>
      )}
    </div>
  );
}
