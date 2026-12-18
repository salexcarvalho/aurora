import { CloudSun, Droplets, Thermometer, Wind } from "lucide-react";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";
import { WeatherAlertItem, WeatherIcon } from "../components/cockpit/WeatherParts";
import { useAuroraWeather } from "../lib/useAurora";
import { clockTime, degrees } from "../lib/auroraFormat";

const DT_CLASS = "flex items-center gap-1";
const DD_CLASS = "text-sm tabular-nums text-slate-100";

function dayLabel(date: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(date);
  if (!match) return date;
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])).toLocaleDateString(
    "pt-BR",
    { weekday: "short", day: "2-digit", month: "2-digit" }
  );
}

function updatedLabel(value: string | null) {
  if (!value) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Página de clima (L3): agora, próximas 12h, 3 dias e todos os alertas INMET/IDAP. */
export function WeatherPage() {
  const weather = useAuroraWeather();
  const data = weather.data;
  const current = data?.current ?? null;
  const updated = updatedLabel(data?.updated_at ?? null);

  return (
    <div className="space-y-6">
      <header>
        <p className="mb-2 text-sm font-medium text-cyan-300">
          Open-Meteo · INMET · IDAP{updated ? ` · atualizado ${updated}` : ""}
        </p>
        <h1 className="flex items-center gap-3 text-balance text-3xl font-semibold text-slate-50">
          <CloudSun className="text-cyan-300" /> Clima
          {data && (
            <span className="text-lg font-normal text-slate-400">
              {data.location.name}/{data.location.uf}
            </span>
          )}
        </h1>
      </header>

      {weather.isLoading && <PanelSkeleton rows={8} />}
      {weather.isError && (
        <PanelError
          message={`Não foi possível carregar o clima. ${weather.error.message}`.trim()}
        />
      )}

      {data && (
        <>
          <CommandPanel title="Agora" eyebrow="Condições atuais" icon={Thermometer}>
            {current ? (
              <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
                <div className="flex items-center gap-3">
                  <WeatherIcon code={current.weather_code} size={44} className="text-cyan-300" />
                  <div>
                    <p className="text-4xl font-semibold tabular-nums text-slate-50">
                      {degrees(current.temperature_c)}C
                    </p>
                    <p className="text-sm text-slate-300">{current.description}</p>
                  </div>
                </div>
                <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs text-slate-400 sm:grid-cols-4">
                  <div>
                    <dt className={DT_CLASS}>
                      <Thermometer size={12} aria-hidden="true" /> Sensação
                    </dt>
                    <dd className={DD_CLASS}>{degrees(current.apparent_c)}</dd>
                  </div>
                  <div>
                    <dt className={DT_CLASS}>
                      <Droplets size={12} aria-hidden="true" /> Umidade
                    </dt>
                    <dd className={DD_CLASS}>{Math.round(current.humidity)}%</dd>
                  </div>
                  <div>
                    <dt className={DT_CLASS}>
                      <Wind size={12} aria-hidden="true" /> Vento
                    </dt>
                    <dd className={DD_CLASS}>{Math.round(current.wind_kmh)} km/h</dd>
                  </div>
                  <div>
                    <dt>Chuva agora</dt>
                    <dd className={DD_CLASS}>{current.precipitation_mm} mm</dd>
                  </div>
                </dl>
              </div>
            ) : (
              <PanelEmpty>Condições atuais indisponíveis.</PanelEmpty>
            )}
          </CommandPanel>

          <CommandPanel title="Próximas 12 horas" eyebrow="Previsão horária">
            {data.hourly.length ? (
              <ol className="grid grid-cols-3 gap-2 sm:grid-cols-6 xl:grid-cols-12">
                {data.hourly.map((hour) => (
                  <li
                    key={hour.time}
                    className="flex flex-col items-center gap-1 rounded-lg border border-slate-800 bg-slate-900/60 px-2 py-3 text-xs"
                  >
                    <span className="tabular-nums text-slate-400">{clockTime(hour.time)}</span>
                    <WeatherIcon code={hour.weather_code} size={18} className="text-cyan-300" />
                    <span className="font-medium tabular-nums text-slate-100">
                      {degrees(hour.temperature_c)}
                    </span>
                    <span className="tabular-nums text-sky-300">
                      {Math.round(hour.precipitation_probability)}% chuva
                    </span>
                    <span className="tabular-nums text-slate-500">{hour.precipitation_mm} mm</span>
                  </li>
                ))}
              </ol>
            ) : (
              <PanelEmpty>Sem previsão horária disponível.</PanelEmpty>
            )}
          </CommandPanel>

          <CommandPanel title="Próximos 3 dias" eyebrow="Previsão diária">
            {data.daily.length ? (
              <ul className="grid gap-3 md:grid-cols-3">
                {data.daily.map((day) => (
                  <li
                    key={day.date}
                    className="rounded-xl border border-slate-800 bg-slate-900/60 p-4"
                  >
                    <p className="text-xs font-medium capitalize text-slate-400">
                      {dayLabel(day.date)}
                    </p>
                    <div className="mt-2 flex items-center gap-3">
                      <WeatherIcon code={day.weather_code} size={28} className="text-cyan-300" />
                      <p className="text-lg font-semibold tabular-nums text-slate-50">
                        <span className="sr-only">Mínima </span>
                        {degrees(day.t_min)}
                        <span className="px-1 text-slate-600" aria-hidden="true">
                          /
                        </span>
                        <span className="sr-only"> máxima </span>
                        {degrees(day.t_max)}
                      </p>
                    </div>
                    <p className="mt-1 text-xs text-slate-300">{day.description}</p>
                    <p className="mt-1 text-xs tabular-nums text-sky-300">
                      Chuva até {Math.round(day.precipitation_probability_max)}% ·{" "}
                      {day.precipitation_sum_mm} mm
                    </p>
                  </li>
                ))}
              </ul>
            ) : (
              <PanelEmpty>Sem previsão diária disponível.</PanelEmpty>
            )}
          </CommandPanel>

          <CommandPanel
            title="Alertas meteorológicos"
            eyebrow={`${data.alerts.length} ativos · INMET e IDAP`}
          >
            {data.alerts.length ? (
              <ul className="space-y-3" aria-label="Alertas ativos">
                {data.alerts.map((alert) => (
                  <WeatherAlertItem key={alert.id} alert={alert} detailed />
                ))}
              </ul>
            ) : (
              <PanelEmpty>Sem alertas ativos para a sua região.</PanelEmpty>
            )}
          </CommandPanel>
        </>
      )}
    </div>
  );
}

export default WeatherPage;
