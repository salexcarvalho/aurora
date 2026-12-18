import { FileText } from "lucide-react";
import { formatTime } from "../statusMeta";
import type { Artifact, ArtifactKind, SquadAgent } from "../types";

const KIND_LABEL: Record<ArtifactKind, string> = {
  document: "documento",
  dataset: "conjunto de dados",
  report: "relatório",
};

type Props = { agents: SquadAgent[]; artifacts: Artifact[] };

export function ArtifactsPanel({ agents, artifacts }: Readonly<Props>) {
  const nameOf = (id: string) => agents.find((agent) => agent.id === id)?.name ?? id;

  return (
    <section
      aria-labelledby="artifacts-title"
      className="rounded-xl border border-aurora-navy-line p-4"
    >
      <h3 id="artifacts-title" className="mb-3 text-sm font-semibold text-aurora-ivory">
        Artefatos
      </h3>
      {artifacts.length === 0 ? (
        <p className="text-sm text-aurora-ivory-dim">Nenhum artefato gerado ainda.</p>
      ) : (
        <ul className="space-y-2">
          {artifacts.map((artifact) => (
            <li key={artifact.id} className="flex items-center gap-2 text-sm text-aurora-ivory">
              <FileText className="h-4 w-4 text-aurora-ivory-dim" aria-hidden="true" />
              <span className="font-medium">{artifact.name}</span>
              <span className="text-xs text-aurora-ivory-dim">
                {KIND_LABEL[artifact.kind]} · {nameOf(artifact.agentId)} · {formatTime(artifact.at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
