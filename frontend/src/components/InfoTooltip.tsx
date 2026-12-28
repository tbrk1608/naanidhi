"use client";

import React from "react";
import { Info } from "lucide-react";

interface InfoTooltipProps {
  text: string;
  align?: "left" | "center" | "right";
  position?: "top" | "bottom";
  className?: string;
}

export function InfoTooltip({
  text,
  align = "center",
  position = "bottom",
  className = "",
}: InfoTooltipProps) {
  const alignClass =
    align === "left"
      ? "left-0"
      : align === "right"
      ? "right-0"
      : "left-1/2 -translate-x-1/2";

  const posClass =
    position === "top" ? "bottom-full mb-2" : "top-full mt-2";

  return (
    <span
      className={`relative inline-flex items-center group align-middle ${className}`}
    >
      <button
        type="button"
        aria-label={text}
        className="inline-flex items-center justify-center rounded-full p-0.5 transition-opacity opacity-55 hover:opacity-100 focus:opacity-100 focus:outline-none cursor-help"
        style={{ color: "var(--vf-ink-muted)" }}
      >
        <Info className="w-3.5 h-3.5" />
      </button>
      <span
        role="tooltip"
        className={`pointer-events-none opacity-0 invisible group-hover:opacity-100 group-hover:visible group-focus-within:opacity-100 group-focus-within:visible transition-all duration-150 absolute z-50 w-60 rounded-lg border px-3 py-2 text-[11px] leading-relaxed font-normal normal-case tracking-normal text-left shadow-lg ${alignClass} ${posClass}`}
        style={{
          backgroundColor: "var(--vf-surface)",
          borderColor: "var(--vf-border)",
          color: "var(--vf-ink)",
        }}
      >
        {text}
      </span>
    </span>
  );
}
