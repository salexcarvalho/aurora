import type { ReactNode } from "react";

export const LABEL = "text-xs text-neutral-400";
export const VALUE = "text-neutral-200";
export const SUBTLE = "text-neutral-500";
export const INPUT =
  "mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-200";
export const PRIMARY_BUTTON =
  "flex items-center gap-2 rounded-lg bg-sky-500/15 px-3 py-2 text-xs text-sky-200 ring-1 ring-sky-500/30 disabled:opacity-50";
export const SECONDARY_BUTTON =
  "flex items-center gap-2 rounded-lg bg-neutral-800 px-3 py-2 text-xs text-neutral-200 disabled:opacity-40";

export function Block({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <fieldset className="rounded-xl border border-neutral-800 bg-neutral-950/50 p-4">
      <legend className="px-1 text-sm font-medium text-neutral-200">{title}</legend>
      {hint && <p className="mb-3 text-[11px] text-neutral-500">{hint}</p>}
      {children}
    </fieldset>
  );
}
