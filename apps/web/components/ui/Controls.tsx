"use client";

import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

export function Slider({
  id,
  label,
  value,
  min,
  max,
  step,
  suffix = "",
  onChange,
}: {
  id: string;
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  suffix?: string;
  onChange: (val: number) => void;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-xs">
        <label htmlFor={id} className="text-studio-muted">
          {label}
        </label>
        <span className="font-mono text-[11px] text-studio-text">
          {Number.isInteger(step) ? value : value.toFixed(2)}
          {suffix}
        </span>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className="studio-slider w-full cursor-pointer"
      />
    </div>
  );
}

export function Switch({
  id,
  checked,
  onChange,
  label,
  hint,
}: {
  id: string;
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: string;
  hint?: string;
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      {(label || hint) && (
        <div className="min-w-0">
          {label && (
            <label
              htmlFor={id}
              className="block cursor-pointer text-xs font-medium text-studio-text"
            >
              {label}
            </label>
          )}
          {hint && <p className="text-[11px] text-studio-dim">{hint}</p>}
        </div>
      )}
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors ${
          checked
            ? "border-accent bg-accent"
            : "border-studio-borderStrong bg-studio-inset"
        }`}
      >
        <span
          className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow transition-transform ${
            checked ? "translate-x-4" : "translate-x-0.5"
          }`}
        />
      </button>
    </div>
  );
}

export function Segmented<T extends string>({
  id,
  value,
  options,
  onChange,
  size = "md",
}: {
  id: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (val: T) => void;
  size?: "sm" | "md";
}) {
  return (
    <div
      id={id}
      className="inline-flex rounded-lg border border-studio-border bg-studio-inset p-0.5"
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            onClick={() => onChange(opt.value)}
            className={`rounded-md font-medium transition-all ${
              size === "sm" ? "px-2.5 py-1 text-[11px]" : "px-3 py-1.5 text-xs"
            } ${
              active
                ? "bg-studio-elevated text-studio-text shadow-sm ring-1 ring-white/10"
                : "text-studio-muted hover:text-studio-text"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

export function Section({
  id,
  title,
  subtitle,
  icon,
  open,
  onToggle,
  rightSlot,
  children,
}: {
  id: string;
  title: string;
  subtitle?: string;
  icon?: ReactNode;
  open: boolean;
  onToggle?: () => void;
  rightSlot?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section id={id} className="studio-surface rounded-xl overflow-hidden">
      <header className="flex items-center justify-between gap-3 px-4 py-3 border-b border-studio-border/60">
        <button
          type="button"
          onClick={onToggle}
          disabled={!onToggle}
          className={`flex min-w-0 flex-1 items-center gap-2.5 text-left ${
            onToggle ? "cursor-pointer" : "cursor-default"
          }`}
        >
          {icon && <span className="text-accent shrink-0">{icon}</span>}
          <div className="min-w-0">
            <h2 className="font-display text-sm font-semibold tracking-tight text-studio-text">
              {title}
            </h2>
            {subtitle && (
              <p className="truncate text-[11px] text-studio-dim">{subtitle}</p>
            )}
          </div>
          {onToggle && (
            <ChevronDown
              className={`ml-auto h-4 w-4 shrink-0 text-studio-muted transition-transform ${
                open ? "rotate-180" : ""
              }`}
            />
          )}
        </button>
        {rightSlot}
      </header>
      {open && <div className="p-4">{children}</div>}
    </section>
  );
}
