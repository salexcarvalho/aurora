import { useEffect, useState } from "react";
import { Settings, LayoutGrid } from "lucide-react";
import { Link } from "react-router-dom";
import { BRAND } from "../../config/brand";
import { ROUTES } from "../../config/routes";

export function HudTopbar({ online }: { online: boolean }) {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);

  return (
    <header className="flex items-center justify-between px-5 py-3 border-b border-cyan-500/10 bg-slate-950/60 backdrop-blur">
      <div className="flex items-center gap-3">
        <span className="font-hud text-lg tracking-[0.3em] text-cyan-300 drop-shadow-[0_0_10px_rgba(34,211,238,0.6)]">
          {BRAND.stylizedName}
        </span>
        <span className="flex items-center gap-1.5 text-[11px] text-emerald-400">
          <span
            className={`w-1.5 h-1.5 rounded-full ${online ? "bg-emerald-400 animate-pulseGlow" : "bg-red-500"}`}
          />
          {online ? "Online" : "Offline"}
        </span>
      </div>

      <div className="flex items-center gap-2 text-sm">
        <div className="rounded-lg bg-slate-900/60 ring-1 ring-cyan-500/10 px-3 py-1.5 tabular-nums text-slate-200">
          {now.toLocaleTimeString("pt-BR")}
          <span className="text-slate-600 mx-2">|</span>
          <span className="text-slate-400">
            {now.toLocaleDateString("pt-BR", { day: "2-digit", month: "long", year: "numeric" })}
          </span>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <Link
          to={ROUTES.cockpit}
          title="Painel completo"
          className="p-2 rounded-lg bg-slate-900/60 ring-1 ring-cyan-500/10 text-slate-400 hover:text-cyan-300 transition"
        >
          <LayoutGrid size={16} />
        </Link>
        <Link
          to="/settings"
          title="Configurações"
          className="p-2 rounded-lg bg-slate-900/60 ring-1 ring-cyan-500/10 text-slate-400 hover:text-cyan-300 transition"
        >
          <Settings size={16} />
        </Link>
      </div>
    </header>
  );
}
