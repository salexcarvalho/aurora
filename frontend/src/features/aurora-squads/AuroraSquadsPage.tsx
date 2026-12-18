import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ROUTES } from "../../config/routes";
import { ActivityTimeline } from "./components/ActivityTimeline";
import { ArtifactsPanel } from "./components/ArtifactsPanel";
import { SquadCard } from "./components/SquadCard";
import { MockSquadEventSource } from "./eventSources";
import { MOCK_EVENTS, MOCK_INITIAL_STATE } from "./mockData";
import { applySquadEvent } from "./reducer";
import type { SquadEvent, SquadsState } from "./types";

const BUTTON =
  "rounded-md border border-aurora-navy-line px-3 py-1.5 text-sm text-aurora-ivory hover:border-aurora-copper focus-visible:outline focus-visible:outline-2 focus-visible:outline-aurora-copper disabled:opacity-50";

const RESET = "reset" as const;

function pageReducer(state: SquadsState, action: SquadEvent | typeof RESET): SquadsState {
  return action === RESET ? MOCK_INITIAL_STATE : applySquadEvent(state, action);
}

export function AuroraSquadsPage() {
  const [state, dispatch] = useReducer(pageReducer, MOCK_INITIAL_STATE);
  const [generation, setGeneration] = useState(0);
  const [remaining, setRemaining] = useState(MOCK_EVENTS.length);
  const sourceRef = useRef<MockSquadEventSource | null>(null);

  useEffect(() => {
    const source = new MockSquadEventSource(MOCK_EVENTS);
    sourceRef.current = source;
    const unsubscribe = source.subscribe((event) => {
      dispatch(event);
      setRemaining(source.remaining);
    });
    return () => {
      unsubscribe();
      source.close();
    };
  }, [generation]);

  const allAgents = useMemo(() => state.squads.flatMap((squad) => squad.agents), [state]);
  const activities = useMemo(() => state.squads.flatMap((squad) => squad.activities), [state]);
  const handoffs = useMemo(() => state.squads.flatMap((squad) => squad.handoffs), [state]);
  const artifacts = useMemo(() => state.squads.flatMap((squad) => squad.artifacts), [state]);

  return (
    <div className="min-h-full bg-aurora-navy p-4 text-aurora-ivory md:p-6">
      <div
        role="note"
        className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-aurora-copper/60 px-4 py-2"
      >
        <span className="rounded bg-aurora-copper px-2 py-0.5 text-xs font-bold tracking-widest text-aurora-navy">
          EXPERIMENTAL
        </span>
        <p className="text-sm text-aurora-ivory-dim">
          Prévia visual com dados fictícios. Não está conectada a agentes reais nem executa tarefas.
        </p>
      </div>

      <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Aurora — squads em trabalho</h1>
        <div className="flex gap-2">
          <Link to={ROUTES.execucoes} className={BUTTON}>
            Ver execuções no Orca
          </Link>
          <button
            type="button"
            className={BUTTON}
            disabled={remaining === 0}
            onClick={() => sourceRef.current?.emitNext()}
          >
            Avançar evento simulado
          </button>
          <button
            type="button"
            className={BUTTON}
            onClick={() => {
              dispatch(RESET);
              setRemaining(MOCK_EVENTS.length);
              setGeneration((value) => value + 1);
            }}
          >
            Reiniciar simulação
          </button>
        </div>
      </header>
      <p className="mb-4 text-xs text-aurora-ivory-dim" aria-live="polite">
        Eventos restantes na simulação: {remaining}
      </p>

      <div className="grid gap-4 lg:grid-cols-2">
        {state.squads.map((squad) => (
          <SquadCard key={squad.id} squad={squad} />
        ))}
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <section
          aria-labelledby="timeline-title"
          className="rounded-xl border border-aurora-navy-line p-4"
        >
          <h2 id="timeline-title" className="mb-3 text-sm font-semibold">
            Atividade e handoffs
          </h2>
          <ActivityTimeline agents={allAgents} activities={activities} handoffs={handoffs} />
        </section>
        <ArtifactsPanel agents={allAgents} artifacts={artifacts} />
      </div>
    </div>
  );
}
