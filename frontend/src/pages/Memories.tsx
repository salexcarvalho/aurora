import { FormEvent, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BrainCircuit, Plus, Trash2, ToggleLeft, ToggleRight } from "lucide-react";
import { api } from "../lib/api";
import type { AgentMemory } from "../types";

function splitTags(value: string) {
  return value
    .split(",")
    .map((tag) => tag.trim())
    .filter(Boolean)
    .slice(0, 12);
}

export function MemoriesPage() {
  const qc = useQueryClient();
  const [agentFilter, setAgentFilter] = useState("");
  const [scope, setScope] = useState<AgentMemory["scope"]>("agent");
  const [memoryType, setMemoryType] = useState<AgentMemory["memory_type"]>("agent");
  const [agentId, setAgentId] = useState("");
  const [projectId, setProjectId] = useState("");
  const [content, setContent] = useState("");
  const [tags, setTags] = useState("");
  const [importance, setImportance] = useState(3);

  const agents = useQuery({ queryKey: ["agents"], queryFn: api.listAgents });
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const memories = useQuery({
    queryKey: ["memories", agentFilter],
    queryFn: () =>
      api.listMemories({
        agent_id: agentFilter || undefined,
        include_global: true,
        active: undefined,
      }),
  });

  const agentById = useMemo(
    () => new Map((agents.data ?? []).map((agent) => [agent.id, agent])),
    [agents.data]
  );

  const create = useMutation({
    mutationFn: () =>
      api.createMemory({
        scope,
        memory_type: memoryType,
        agent_id: scope === "agent" ? agentId || null : null,
        project_id: scope === "project" ? projectId || null : null,
        content,
        tags: splitTags(tags),
        importance,
      }),
    onSuccess: () => {
      setContent("");
      setTags("");
      setImportance(3);
      qc.invalidateQueries({ queryKey: ["memories"] });
    },
  });

  const toggle = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      api.updateMemory(id, { active }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["memories"] }),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteMemory(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["memories"] }),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!content.trim()) return;
    create.mutate();
  }

  return (
    <div className="max-w-6xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Memórias</h1>
          <p className="mt-1 text-sm text-neutral-500">
            Fatos persistentes usados pelos agentes como contexto controlado.
          </p>
        </div>
        <select
          value={agentFilter}
          onChange={(event) => setAgentFilter(event.target.value)}
          className="rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm"
        >
          <option value="">todas as memórias</option>
          {agents.data?.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {agent.name}
            </option>
          ))}
        </select>
      </header>

      <form
        onSubmit={submit}
        className="grid gap-3 rounded-lg border border-cyan-500/15 bg-neutral-950/55 p-4 md:grid-cols-[160px_180px_minmax(0,1fr)_140px]"
      >
        <select
          value={scope}
          onChange={(event) => setScope(event.target.value as AgentMemory["scope"])}
          className="rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm"
        >
          <option value="agent">por agente</option>
          <option value="global">global</option>
          <option value="user">usuário</option>
          <option value="project">projeto</option>
        </select>

        <select
          value={memoryType}
          onChange={(event) => setMemoryType(event.target.value as AgentMemory["memory_type"])}
          className="rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm"
        >
          <option value="agent">agent</option>
          <option value="user">user</option>
          <option value="project">project</option>
          <option value="working">working</option>
          <option value="long_term">long term</option>
        </select>

        <select
          value={agentId}
          disabled={scope !== "agent"}
          onChange={(event) => setAgentId(event.target.value)}
          className="rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm disabled:opacity-50"
        >
          <option value="">selecione o agente</option>
          {agents.data?.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {agent.name}
            </option>
          ))}
        </select>

        <select
          value={projectId}
          disabled={scope !== "project"}
          onChange={(event) => setProjectId(event.target.value)}
          className="rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm disabled:opacity-50"
        >
          <option value="">selecione o projeto</option>
          {projects.data?.map((project) => (
            <option key={project.id} value={project.id}>
              {project.name}
            </option>
          ))}
        </select>

        <select
          value={importance}
          onChange={(event) => setImportance(Number(event.target.value))}
          className="rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm"
        >
          <option value={5}>importância 5</option>
          <option value={4}>importância 4</option>
          <option value={3}>importância 3</option>
          <option value={2}>importância 2</option>
          <option value={1}>importância 1</option>
        </select>

        <textarea
          value={content}
          onChange={(event) => setContent(event.target.value)}
          placeholder="Ex.: Para respostas de arquitetura, priorizar soluções simples, auditáveis e reversíveis."
          rows={3}
          className="resize-none rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm outline-none focus:border-cyan-500 md:col-span-4"
        />

        <input
          value={tags}
          onChange={(event) => setTags(event.target.value)}
          placeholder="tags separadas por vírgula"
          className="rounded-lg border border-neutral-800 bg-neutral-900/70 px-3 py-2 text-sm outline-none focus:border-cyan-500 md:col-span-3"
        />
        <button
          disabled={
            create.isPending ||
            (scope === "agent" && !agentId) ||
            (scope === "project" && !projectId)
          }
          className="flex items-center justify-center gap-2 rounded-lg bg-cyan-500/20 px-3 py-2 text-sm text-cyan-200 ring-1 ring-cyan-500/35 transition hover:bg-cyan-500/30 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Plus size={16} />
          Salvar
        </button>
      </form>

      <div className="grid gap-3 lg:grid-cols-2">
        {memories.data?.map((memory) => {
          const agent = memory.agent_id ? agentById.get(memory.agent_id) : null;
          return (
            <article
              key={memory.id}
              className={`rounded-lg border bg-neutral-950/55 p-4 ${
                memory.active ? "border-neutral-800" : "border-neutral-800/40 opacity-55"
              }`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-center gap-2">
                  <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-cyan-500/10 text-cyan-200 ring-1 ring-cyan-500/20">
                    <BrainCircuit size={17} />
                  </span>
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold text-neutral-100">
                      {memory.scope === "global"
                        ? "Global"
                        : memory.scope === "project"
                          ? "Projeto"
                          : memory.scope === "user"
                            ? "Usuário"
                            : (agent?.name ?? memory.agent_id ?? "Agente")}
                    </div>
                    <div className="text-xs text-neutral-600">
                      {memory.memory_type} · importância {memory.importance} ·{" "}
                      {memory.tokens_estimate} tokens
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => toggle.mutate({ id: memory.id, active: !memory.active })}
                    title={memory.active ? "Desativar" : "Ativar"}
                    className="text-neutral-500 transition hover:text-cyan-300"
                  >
                    {memory.active ? <ToggleRight size={20} /> : <ToggleLeft size={20} />}
                  </button>
                  <button
                    onClick={() => remove.mutate(memory.id)}
                    title="Remover"
                    className="text-neutral-500 transition hover:text-red-300"
                  >
                    <Trash2 size={17} />
                  </button>
                </div>
              </div>
              <p className="mt-3 text-sm leading-relaxed text-neutral-300">{memory.content}</p>
              {memory.tags.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {memory.tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded bg-neutral-800/80 px-2 py-1 text-[10px] text-neutral-400"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              )}
            </article>
          );
        })}
      </div>

      {memories.data?.length === 0 && (
        <div className="rounded-lg border border-neutral-800 bg-neutral-950/45 p-6 text-sm text-neutral-500">
          Nenhuma memória registrada.
        </div>
      )}
    </div>
  );
}
