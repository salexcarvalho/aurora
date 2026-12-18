import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { RefObject } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Orbit, Play } from "lucide-react";
import { api } from "../lib/api";
import { cn } from "../lib/cn";
import { CommandPanel, PanelEmpty, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";
import type { AgentEntry, AgentState } from "../types";

const STATE_COLOR_VAR: Record<AgentState, string> = {
  ok: "var(--green)",
  stale: "var(--yellow)",
  error: "var(--red)",
  idle: "var(--txt3)",
  off: "var(--txt3)",
};

const STATE_LABEL: Record<AgentState, string> = {
  ok: "Em dia",
  stale: "Atrasado",
  error: "Erro",
  idle: "Nunca rodou",
  off: "Desligado",
};

const numberPt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

function formatRelative(iso: string | null): string {
  if (!iso) return "nunca rodou";
  const minutes = (Date.now() - new Date(iso).getTime()) / 60000;
  if (minutes < 1) return "agora mesmo";
  if (minutes < 60) return `há ${Math.round(minutes)} min`;
  const hours = minutes / 60;
  if (hours < 24) return `há ${numberPt.format(hours)} h`;
  return `há ${Math.round(hours / 24)} d`;
}

function formatNextIn(minutes: number | null): string {
  if (minutes === null) return "—";
  if (minutes <= 0) return "a qualquer momento";
  if (minutes < 60) return `em ${Math.round(minutes)} min`;
  return `em ${numberPt.format(minutes / 60)} h`;
}

function formatCadence(everyMin: number | null): string {
  if (everyMin === null) return "contínuo";
  if (everyMin === 1440) return "1× por dia";
  if (everyMin % 60 === 0) return `1× a cada ${everyMin / 60} h`;
  return `${Math.round(everyMin)} em ${Math.round(everyMin)} min`;
}

function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

function cssId(id: string): string {
  return id.replace(/[^a-zA-Z0-9_-]/g, "-");
}

function hexPoints(r: number): string {
  return Array.from({ length: 6 }, (_, i) => {
    const angle = (Math.PI / 3) * i - Math.PI / 2;
    return `${(r * Math.cos(angle)).toFixed(2)},${(r * Math.sin(angle)).toFixed(2)}`;
  }).join(" ");
}

const POLL_MS = 20_000;
const W = 900;
const H = 520;
const CX = W / 2;
const CY = H / 2 + 8;
const RX = 340;
const RY = 165;
const NODE_R = 30;
const RING_R = NODE_R + 10;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_R;

interface Laid extends AgentEntry {
  x: number;
  y: number;
}

interface Pulse {
  agentId: string;
  t: number;
  speed: number;
}

function flashCore(el: SVGCircleElement | null) {
  if (!el) return;
  el.classList.add("proc-core-flash");
  window.setTimeout(() => el.classList.remove("proc-core-flash"), 220);
}

export function ProcessosPage() {
  const queryClient = useQueryClient();
  const snapshotQuery = useQuery({
    queryKey: ["autonomous-snapshot"],
    queryFn: api.getAutonomousSnapshot,
    refetchInterval: () => (document.visibilityState === "visible" ? POLL_MS : false),
  });

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  const fetchedAtRef = useRef(Date.now());
  const svgRef = useRef<SVGSVGElement | null>(null);
  const coreRef = useRef<SVGCircleElement | null>(null);
  const rafRef = useRef<number | null>(null);
  const pulsesRef = useRef<Pulse[]>([]);
  const laidRef = useRef<Laid[]>([]);
  const visibleRef = useRef(document.visibilityState === "visible");
  const reducedMotionRef = useRef(
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );

  useEffect(() => {
    fetchedAtRef.current = Date.now();
  }, [snapshotQuery.dataUpdatedAt]);

  const agents = useMemo(() => snapshotQuery.data?.agents ?? [], [snapshotQuery.data]);

  const laid = useMemo<Laid[]>(
    () =>
      agents.map((agent, index) => {
        const angle = (index / Math.max(1, agents.length)) * Math.PI * 2 - Math.PI / 2;
        return { ...agent, x: CX + RX * Math.cos(angle), y: CY + RY * Math.sin(angle) };
      }),
    [agents]
  );
  laidRef.current = laid;

  const selected = laid.find((agent) => agent.id === selectedId) ?? null;

  // Só anima/consulta enquanto a aba está visível — sem custo em segundo plano.
  useEffect(() => {
    function onVisibility() {
      visibleRef.current = document.visibilityState === "visible";
    }
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  const healthyKey = laid
    .filter((agent) => agent.state === "ok")
    .map((agent) => agent.id)
    .join(",");

  useEffect(() => {
    const healthyIds = healthyKey ? healthyKey.split(",") : [];
    if (!healthyIds.length || reducedMotionRef.current) {
      pulsesRef.current = [];
      return;
    }
    const count = Math.min(10, Math.max(3, healthyIds.length));
    pulsesRef.current = Array.from({ length: count }, () => ({
      agentId: healthyIds[Math.floor(Math.random() * healthyIds.length)],
      t: Math.random(),
      speed: 0.006 + Math.random() * 0.01,
    }));
  }, [healthyKey]);

  const tick = useCallback(() => {
    rafRef.current = requestAnimationFrame(tick);
    if (!visibleRef.current || !svgRef.current) return;
    const elapsedMin = (Date.now() - fetchedAtRef.current) / 60000;
    const nodes = laidRef.current;

    for (const agent of nodes) {
      const ring = svgRef.current.querySelector<SVGCircleElement>(`#ring-${cssId(agent.id)}`);
      const node = svgRef.current.querySelector<SVGGElement>(`#node-${cssId(agent.id)}`);
      if (ring) {
        if (agent.phase === null || agent.every_min === null) {
          ring.style.strokeDasharray = `${RING_CIRCUMFERENCE * 0.16} ${RING_CIRCUMFERENCE * 0.84}`;
          ring.style.strokeDashoffset = "0";
          ring.classList.toggle("proc-ring-spin", !reducedMotionRef.current);
          ring.classList.remove("proc-ring-near");
        } else {
          const localPhase = Math.min(1, agent.phase + elapsedMin / agent.every_min);
          ring.style.strokeDasharray = `${RING_CIRCUMFERENCE}`;
          ring.style.strokeDashoffset = `${RING_CIRCUMFERENCE * (1 - localPhase)}`;
          ring.classList.remove("proc-ring-spin");
          ring.classList.toggle(
            "proc-ring-near",
            localPhase >= 0.92 && agent.state !== "off" && !reducedMotionRef.current
          );
        }
      }
      if (node)
        node.classList.toggle(
          "proc-node-error",
          agent.state === "error" && !reducedMotionRef.current
        );
    }

    if (reducedMotionRef.current) return;

    const layer = svgRef.current.querySelector<SVGGElement>("#pulse-layer");
    if (layer) {
      const byId = new Map(nodes.map((agent) => [agent.id, agent]));
      pulsesRef.current.forEach((pulse, index) => {
        pulse.t += pulse.speed;
        if (pulse.t >= 1) {
          const healthy = nodes.filter((agent) => agent.state === "ok");
          if (!healthy.length) return;
          pulse.agentId = healthy[Math.floor(Math.random() * healthy.length)].id;
          pulse.t = 0;
          flashCore(coreRef.current);
        }
        const agent = byId.get(pulse.agentId);
        if (!agent) return;
        const ease = pulse.t * pulse.t;
        const x = agent.x + (CX - agent.x) * ease;
        const y = agent.y + (CY - agent.y) * ease;
        let dot = layer.querySelector<SVGCircleElement>(`#pulse-${index}`);
        if (!dot) {
          dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
          dot.setAttribute("id", `pulse-${index}`);
          dot.setAttribute("r", "2.6");
          dot.setAttribute("fill", "var(--primary)");
          layer.appendChild(dot);
        }
        dot.setAttribute("cx", String(x));
        dot.setAttribute("cy", String(y));
        dot.setAttribute("opacity", String(Math.sin(pulse.t * Math.PI) * 0.9 + 0.1));
      });
    }
  }, []);

  useEffect(() => {
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, [tick]);

  const runAgent = useMutation({
    mutationFn: (agent: AgentEntry) => {
      if (!agent.run) throw new Error("Este processo não pode ser forçado.");
      return api.runAgentAction(agent.run);
    },
    onMutate: (agent: AgentEntry) => {
      setRunning(agent.id);
      setRunError(null);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["autonomous-snapshot"] });
    },
    onError: (mutationError: Error) => setRunError(mutationError.message),
    onSettled: () => setRunning(null),
  });

  function selectAgent(id: string) {
    setSelectedId((current) => (current === id ? null : id));
  }

  const error = snapshotQuery.error as Error | undefined;
  const resumo = snapshotQuery.data?.resumo;

  return (
    <div className="space-y-6">
      <header>
        <p className="mb-2 text-sm font-medium text-cyan-300">
          Telemetria em tempo real · zero IA · zero rede externa
        </p>
        <h1 className="flex items-center gap-3 text-balance text-3xl font-semibold text-slate-50">
          <Orbit className="text-cyan-300" /> Execuções autônomas
        </h1>
        <p className="mt-2 text-pretty text-sm text-slate-400">
          Cada arco, pulso e cor é função de um dado real do backend — nunca decoração.
        </p>
      </header>

      {error && <PanelError message={error.message} />}
      {runError && <PanelError message={runError} />}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <CommandPanel
          title="Constelação"
          eyebrow={resumo ? `${resumo.total} processos` : undefined}
        >
          {snapshotQuery.isLoading ? (
            <PanelSkeleton rows={10} />
          ) : !agents.length ? (
            <PanelEmpty>Nenhum processo autônomo encontrado.</PanelEmpty>
          ) : (
            <div className="w-full overflow-x-auto">
              <svg
                ref={svgRef}
                viewBox={`0 0 ${W} ${H}`}
                className="proc-svg mx-auto block w-full min-w-[420px] max-w-3xl"
                role="img"
                aria-label="Constelação de processos autônomos"
              >
                <ConstellationDefs />
                {laid.map((agent) => (
                  <line
                    key={`ray-${agent.id}`}
                    x1={CX}
                    y1={CY}
                    x2={agent.x}
                    y2={agent.y}
                    stroke="var(--border-strong)"
                    strokeWidth={1}
                    opacity={0.25}
                  />
                ))}
                <g id="pulse-layer" />
                <CoreOrb coreRef={coreRef} />
                {laid.map((agent) => (
                  <AgentNode
                    key={agent.id}
                    agent={agent}
                    selected={agent.id === selectedId}
                    onSelect={() => selectAgent(agent.id)}
                  />
                ))}
              </svg>
            </div>
          )}
        </CommandPanel>

        <div className="space-y-4">
          <CommandPanel title="Resumo" contentClassName="space-y-2">
            {resumo ? (
              <>
                <SummaryRow label="Em dia" value={resumo.ok} colorVar="var(--green)" />
                <SummaryRow label="Pedem atenção" value={resumo.atencao} colorVar="var(--yellow)" />
                <SummaryRow label="Desligados" value={resumo.off} colorVar="var(--txt3)" />
              </>
            ) : (
              <PanelSkeleton rows={3} />
            )}
          </CommandPanel>

          <CommandPanel
            title={selected ? selected.nome : "Detalhe"}
            eyebrow={selected ? STATE_LABEL[selected.state] : "Selecione um processo"}
          >
            {selected ? (
              <div className="space-y-3 text-sm">
                <p className="text-slate-400">{selected.faz}</p>
                <dl className="space-y-1 text-xs text-slate-500">
                  <Row label="Cadência" value={formatCadence(selected.every_min)} />
                  <Row label="Última rodada" value={formatRelative(selected.last)} />
                  <Row label="Próxima" value={formatNextIn(selected.next_in_min)} />
                  {selected.metric && <Row label="Resultado" value={selected.metric} />}
                  <Row label="Onde mora" value={selected.arquivo} />
                </dl>
                <p className="rounded-lg border border-slate-800 bg-slate-900/60 p-2 text-xs text-slate-300">
                  {selected.detail}
                </p>
                {selected.run && (
                  <button
                    type="button"
                    onClick={() => runAgent.mutate(selected)}
                    disabled={running === selected.id}
                    className="flex min-h-9 w-full items-center justify-center gap-2 rounded-lg bg-cyan-400 px-3 text-sm font-semibold text-slate-950 hover:bg-cyan-300 disabled:opacity-50"
                  >
                    <Play size={14} /> {running === selected.id ? "Rodando…" : "Rodar agora"}
                  </button>
                )}
              </div>
            ) : (
              <PanelEmpty>Clique num processo na constelação ou na lista.</PanelEmpty>
            )}
          </CommandPanel>

          <CommandPanel title="Todos os processos" contentClassName="space-y-1">
            {laid.map((agent) => (
              <button
                key={agent.id}
                type="button"
                aria-pressed={agent.id === selectedId}
                onClick={() => selectAgent(agent.id)}
                className={cn(
                  "flex min-h-10 w-full items-center gap-3 rounded-lg px-3 text-left text-sm text-slate-400 hover:bg-slate-900 hover:text-slate-200",
                  agent.id === selectedId &&
                    "bg-slate-900 text-slate-100 ring-1 ring-inset ring-cyan-500/20"
                )}
              >
                <span
                  className="size-2.5 shrink-0 rounded-full"
                  style={{ background: STATE_COLOR_VAR[agent.state] }}
                />
                <span className="min-w-0 flex-1 truncate">{agent.nome}</span>
                <span className="shrink-0 text-xs text-slate-600">{STATE_LABEL[agent.state]}</span>
              </button>
            ))}
          </CommandPanel>
        </div>
      </div>

      <style>{PROC_STYLES}</style>
    </div>
  );
}

function ConstellationDefs() {
  return (
    <defs>
      <radialGradient id="procCoreGrad" cx="35%" cy="30%" r="70%">
        <stop offset="0%" style={{ stopColor: "var(--primary)" }} />
        <stop offset="100%" style={{ stopColor: "var(--accent)" }} />
      </radialGradient>
      <filter id="procGlow" x="-80%" y="-80%" width="260%" height="260%">
        <feGaussianBlur stdDeviation="4" result="blur" />
        <feMerge>
          <feMergeNode in="blur" />
          <feMergeNode in="SourceGraphic" />
        </feMerge>
      </filter>
    </defs>
  );
}

function CoreOrb({ coreRef }: { coreRef: RefObject<SVGCircleElement> }) {
  return (
    <g transform={`translate(${CX} ${CY})`}>
      <circle
        r={92}
        fill="none"
        stroke="var(--primary)"
        strokeWidth={2}
        strokeDasharray="18 14"
        opacity={0.5}
        className="proc-core-ring1"
      />
      <circle
        r={74}
        fill="none"
        stroke="var(--accent)"
        strokeWidth={2}
        strokeDasharray="10 22"
        opacity={0.45}
        className="proc-core-ring2"
      />
      <circle
        r={58}
        fill="none"
        stroke="var(--primary)"
        strokeWidth={1.5}
        strokeDasharray="4 10"
        opacity={0.4}
        className="proc-core-ring3"
      />
      <circle
        ref={coreRef}
        r={40}
        fill="url(#procCoreGrad)"
        filter="url(#procGlow)"
        className="proc-core-breathe"
      />
      <text y={7} textAnchor="middle" fontSize={22}>
        🪐
      </text>
    </g>
  );
}

function AgentNode({
  agent,
  selected,
  onSelect,
}: {
  agent: Laid;
  selected: boolean;
  onSelect: () => void;
}) {
  const color = STATE_COLOR_VAR[agent.state];
  const idSafe = cssId(agent.id);
  const initialDash =
    agent.phase === null
      ? { strokeDasharray: `${RING_CIRCUMFERENCE * 0.16} ${RING_CIRCUMFERENCE * 0.84}` }
      : {
          strokeDasharray: `${RING_CIRCUMFERENCE}`,
          strokeDashoffset: `${RING_CIRCUMFERENCE * (1 - agent.phase)}`,
        };

  return (
    <g
      id={`node-${idSafe}`}
      data-id={agent.id}
      transform={`translate(${agent.x} ${agent.y})`}
      onClick={onSelect}
      role="button"
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect();
        }
      }}
      style={{ cursor: "pointer" }}
      className="proc-node"
    >
      <title>
        {`${agent.nome} — ${STATE_LABEL[agent.state]}\n${agent.faz}\nÚltima: ${formatRelative(agent.last)} · Próxima: ${formatNextIn(agent.next_in_min)}`}
      </title>
      <circle
        id={`ring-${idSafe}`}
        r={RING_R}
        fill="none"
        stroke={color}
        strokeWidth={3}
        strokeLinecap="round"
        transform="rotate(-90)"
        opacity={agent.state === "off" ? 0.35 : 0.9}
        style={initialDash}
      />
      <circle r={RING_R} fill="none" stroke="var(--border)" strokeWidth={1} opacity={0.35} />
      <polygon
        points={hexPoints(NODE_R)}
        fill={color}
        fillOpacity={agent.state === "off" ? 0.25 : 0.85}
        stroke={selected ? "var(--primary)" : "var(--border-strong)"}
        strokeWidth={selected ? 2.5 : 1}
      />
      <text y={6} textAnchor="middle" fontSize={17}>
        {agent.icon}
      </text>
      <text y={NODE_R + 18} textAnchor="middle" fontSize={12} fill="var(--txt2)">
        {truncate(agent.nome, 16)}
      </text>
      {agent.metric && (
        <text
          className="proc-secondary"
          y={NODE_R + 32}
          textAnchor="middle"
          fontSize={9}
          fill="var(--txt3)"
        >
          {agent.metric}
        </text>
      )}
    </g>
  );
}

function SummaryRow({
  label,
  value,
  colorVar,
}: {
  label: string;
  value: number;
  colorVar: string;
}) {
  return (
    <div className="flex items-center justify-between text-sm">
      <span className="flex items-center gap-2 text-slate-400">
        <span className="size-2 rounded-full" style={{ background: colorVar }} />
        {label}
      </span>
      <span className="tabular-nums text-slate-100">{value}</span>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt>{label}</dt>
      <dd className="text-right text-slate-300">{value}</dd>
    </div>
  );
}

const PROC_STYLES = `
.proc-ring-spin { transform-box: fill-box; transform-origin: center; animation: proc-spin 6s linear infinite; }
.proc-ring-near { animation: proc-blink 1s ease-in-out infinite; }
.proc-core-ring1 { transform-box: fill-box; transform-origin: center; animation: proc-spin 9s linear infinite; }
.proc-core-ring2 { transform-box: fill-box; transform-origin: center; animation: proc-spin 15s linear infinite reverse; }
.proc-core-ring3 { transform-box: fill-box; transform-origin: center; animation: proc-spin 24s linear infinite; }
.proc-core-breathe { transform-box: fill-box; transform-origin: center; animation: proc-breathe 4.5s ease-in-out infinite; }
.proc-core-flash { filter: brightness(1.9) url(#procGlow); }
.proc-node-error { animation: proc-error-pulse 0.9s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }
.proc-node:focus-visible { outline: 2px solid var(--primary); outline-offset: 4px; }
@keyframes proc-spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
@keyframes proc-blink { 0%, 100% { opacity: 0.9; } 50% { opacity: 0.25; } }
@keyframes proc-breathe { 0%, 100% { transform: scale(1); opacity: 0.9; } 50% { transform: scale(1.08); opacity: 1; } }
@keyframes proc-error-pulse { 0%, 100% { transform: scale(1); } 50% { transform: scale(1.2); } }
@media (max-width: 480px) {
  .proc-secondary { display: none; }
}
@media (prefers-reduced-motion: reduce) {
  .proc-ring-spin, .proc-ring-near, .proc-core-ring1, .proc-core-ring2, .proc-core-ring3, .proc-core-breathe, .proc-node-error {
    animation: none !important;
  }
}
`;
