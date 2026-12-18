import { AlertTriangle } from "lucide-react";

export interface HudNoticeData {
  text: string;
  /** "error" = linha âmbar de erro crítico; "info" = aviso neutro. */
  tone?: "error" | "info";
  action?: { label: string; onClick: () => void };
}

/** Linha curta (âmbar nos erros críticos) logo acima da pill. */
export function HudNotice({ notice }: Readonly<{ notice: HudNoticeData | null }>) {
  if (!notice) return null;
  const isError = (notice.tone ?? "error") === "error";
  return (
    <div
      role={isError ? "alert" : "status"}
      className={`flex max-w-[min(92vw,640px)] items-center gap-2 rounded-full border px-3.5 py-1 text-xs ${
        isError
          ? "border-amber-300/30 bg-amber-400/10 text-amber-100"
          : "border-[#1d3355] bg-[#081022]/70 text-[#9fb3d6]"
      }`}
    >
      {isError && <AlertTriangle size={12} aria-hidden="true" className="shrink-0" />}
      <span className="min-w-0 truncate" title={notice.text}>
        {notice.text}
      </span>
      {notice.action && (
        <button
          type="button"
          onClick={notice.action.onClick}
          className="shrink-0 rounded-full border border-current/30 px-2 py-0.5 text-[11px] underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300/80"
        >
          {notice.action.label}
        </button>
      )}
    </div>
  );
}
