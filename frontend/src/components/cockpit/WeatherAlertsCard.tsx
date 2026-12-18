import { Link } from "react-router-dom";
import { ArrowRight, CloudSun } from "lucide-react";
import { HudCard } from "../hud/HudCard";
import { useAuroraWeather } from "../../lib/useAurora";
import { clockTime, degrees } from "../../lib/auroraFormat";
import { WeatherAlertItem, WeatherIcon } from "./WeatherParts";

const NEXT_HOURS = 6;
const MAX_ALERTS = 3;

/** Cartão do clima atual, próximas horas e alertas ativos INMET/IDAP (L3). */
export function WeatherAlertsCard({ className }: { className?: string }) {
  const weather = useAuroraWeather();
  const data = weather.data;
  const current = data?.current ?? null;
  const alerts = data?.alerts ?? [];
  const hidden = alerts.length - MAX_ALERTS;

  return (
    <HudCard
      title={data ? `Clima · ${data.location.name}/${data.location.uf}` : "Clima"}
      icon={CloudSun}
      className={className}
      action={
        <Link
          to="/clima"
          className="inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-[11px] text-cyan-200 hover:bg-cyan-500/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
        >
          Ver previsão <ArrowRight size={12} aria-hidden="true" />
        </Link>
      }
    >
      {weather.isLoading && (
        <div className="space-y-2" aria-label="Carregando clima">
          {[0, 1, 2].map((row) => (
            <div key={row} className="h-3 animate-pulse rounded bg-slate-800/80" />
          ))}
        </div>
      )}

      {weather.isError && (
        <p
          role="alert"
          className="rounded-md border border-rose-400/20 bg-rose-500/10 px-3 py-2 text-xs text-rose-100"
        >
          Não foi possível carregar o clima.
          {weather.error instanceof Error && weather.error.message
            ? ` ${weather.error.message}`
            : ""}
        </p>
      )}

      {data && (
        <div className="space-y-3">
          {current ? (
            <div className="flex items-center gap-3">
              <WeatherIcon code={current.weather_code} size={32} className="text-cyan-300" />
              <div>
                <p className="text-2xl font-semibold tabular-nums text-slate-50">
                  {degrees(current.temperature_c)}C
                </p>
                <p className="text-xs text-slate-300">
                  {current.description} · sensação {degrees(current.apparent_c)}
                </p>
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-400">Condições atuais indisponíveis.</p>
          )}

          {data.hourly.length > 0 && (
            <ol className="flex gap-2 overflow-x-auto pb-1" aria-label="Próximas horas">
              {data.hourly.slice(0, NEXT_HOURS).map((hour) => (
                <li
                  key={hour.time}
                  className="flex min-w-14 flex-col items-center gap-0.5 rounded-md border border-slate-700/50 bg-slate-900/50 px-2 py-1.5 text-[11px] text-slate-300"
                >
                  <span className="tabular-nums text-slate-400">{clockTime(hour.time)}</span>
                  <WeatherIcon code={hour.weather_code} size={14} className="text-cyan-300" />
                  <span className="tabular-nums text-slate-100">{degrees(hour.temperature_c)}</span>
                  <span className="tabular-nums text-sky-300">
                    {Math.round(hour.precipitation_probability)}%
                  </span>
                </li>
              ))}
            </ol>
          )}

          {alerts.length === 0 ? (
            <p className="rounded-md border border-dashed border-slate-700 px-3 py-3 text-center text-xs text-slate-400">
              Sem alertas ativos
            </p>
          ) : (
            <ul className="space-y-1.5" aria-label="Alertas ativos">
              {alerts.slice(0, MAX_ALERTS).map((alert) => (
                <WeatherAlertItem key={alert.id} alert={alert} />
              ))}
            </ul>
          )}
          {hidden > 0 && <p className="text-[11px] text-slate-500">+{hidden} alertas</p>}
        </div>
      )}
    </HudCard>
  );
}
