import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { AgentCard } from "../components/AgentCard";
import { Users } from "lucide-react";
import { CommandPanel, PanelError, PanelSkeleton } from "../components/ui/CommandPanel";

export function AgentsPage() {
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.listAgents });
  return (
    <div className="space-y-6">
      <header className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
        <div>
          <p className="mb-2 text-sm font-medium text-cyan-300">Aurora</p>
          <h1 className="text-balance text-3xl font-semibold text-slate-50">
            O que o Command Center sabe fazer
          </h1>
          <p className="mt-2 max-w-2xl text-pretty text-sm text-slate-400">
            Capacidades que o orquestrador aciona sozinho quando o assunto pede. Cada uma tem
            responsabilidade, contrato de saída e limites próprios — você fala só com o
            orquestrador.
          </p>
        </div>
      </header>

      <CommandPanel
        title="Capacidades disponíveis"
        eyebrow={`${agents.data?.filter((agent) => agent.enabled).length ?? 0} capacidades ativas`}
        icon={Users}
      >
        {agents.isLoading && <PanelSkeleton rows={8} />}
        {agents.error && <PanelError message={agents.error.message} />}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
          {agents.data?.map((agent) => (
            <AgentCard key={agent.id} agent={agent} />
          ))}
        </div>
      </CommandPanel>
    </div>
  );
}
