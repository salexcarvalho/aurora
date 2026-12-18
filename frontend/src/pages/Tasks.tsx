import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Check, Plus, RotateCcw, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { PriorityBadge } from "../components/badges";
import type { Priority } from "../types";

function today() {
  return new Date().toISOString().slice(0, 10);
}

export function TasksPage() {
  const qc = useQueryClient();
  const [projectFilter, setProjectFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [agentFilter, setAgentFilter] = useState("");
  const tasks = useQuery({
    queryKey: ["tasks", projectFilter, priorityFilter, agentFilter],
    queryFn: () =>
      api.listTasks({
        project_id: projectFilter || undefined,
        priority: priorityFilter || undefined,
        assignee_agent_id: agentFilter || undefined,
      }),
  });
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.listAgents });

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [projectId, setProjectId] = useState("");
  const [agentId, setAgentId] = useState("");
  const [startDate, setStartDate] = useState(today());
  const [endDate, setEndDate] = useState(today());
  const [priority, setPriority] = useState<Priority>("medium");

  const create = useMutation({
    mutationFn: () =>
      api.createTask({
        title,
        description,
        project_id: projectId || null,
        assignee_agent_id: agentId || null,
        start_date: startDate,
        end_date: endDate,
        priority,
      }),
    onSuccess: () => {
      setTitle("");
      setDescription("");
      setStartDate(today());
      setEndDate(today());
      qc.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
  const toggle = useMutation({
    mutationFn: (v: { id: string; status: "open" | "done" }) =>
      api.updateTask(v.id, { status: v.status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tasks"] }),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteTask(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tasks"] }),
  });

  return (
    <div className="max-w-6xl space-y-6">
      <header>
        <h1 className="text-2xl font-bold">Tarefas</h1>
      </header>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (title.trim()) create.mutate();
        }}
        className="grid gap-3 rounded-lg border border-neutral-800 bg-neutral-950/45 p-4 md:grid-cols-2"
      >
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Titulo da tarefa"
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm outline-none focus:border-sky-600 md:col-span-2"
        />
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Detalhes, contexto e criterio de conclusao"
          rows={3}
          className="resize-none bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm outline-none focus:border-sky-600 md:col-span-2"
        />
        <select
          value={projectId}
          onChange={(e) => setProjectId(e.target.value)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm"
        >
          <option value="">sem projeto</option>
          {projects.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <select
          value={agentId}
          onChange={(e) => setAgentId(e.target.value)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm"
        >
          <option value="">sem agente</option>
          {agents.data
            ?.filter((a) => a.id !== "aurora")
            .map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
        </select>
        <input
          type="date"
          value={startDate}
          onChange={(e) => setStartDate(e.target.value)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm"
        />
        <input
          type="date"
          value={endDate}
          onChange={(e) => setEndDate(e.target.value)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm"
        />
        <select
          value={priority}
          onChange={(e) => setPriority(e.target.value as Priority)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm"
        >
          <option value="high">alta</option>
          <option value="medium">media</option>
          <option value="low">baixa</option>
        </select>
        <button
          disabled={create.isPending}
          className="flex items-center justify-center gap-2 rounded-lg bg-sky-500/20 px-3 py-2 text-sm text-sky-200 ring-1 ring-sky-500/40 disabled:opacity-50"
        >
          <Plus size={16} /> Criar
        </button>
      </form>

      <div className="flex flex-wrap gap-2 text-xs">
        <select
          value={projectFilter}
          onChange={(e) => setProjectFilter(e.target.value)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-2 py-1"
        >
          <option value="">todos os projetos</option>
          {projects.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <select
          value={agentFilter}
          onChange={(e) => setAgentFilter(e.target.value)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-2 py-1"
        >
          <option value="">todos os agentes</option>
          {agents.data
            ?.filter((a) => a.id !== "aurora")
            .map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
        </select>
        <select
          value={priorityFilter}
          onChange={(e) => setPriorityFilter(e.target.value)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-2 py-1"
        >
          <option value="">todas as prioridades</option>
          <option value="high">alta</option>
          <option value="medium">media</option>
          <option value="low">baixa</option>
        </select>
      </div>

      <ul className="grid gap-3 lg:grid-cols-2">
        {tasks.data?.map((t) => (
          <li
            key={t.id}
            className="flex items-start gap-3 rounded-lg border border-neutral-800 bg-neutral-900/50 px-4 py-3"
          >
            <button
              onClick={() =>
                toggle.mutate({ id: t.id, status: t.status === "open" ? "done" : "open" })
              }
              className={`mt-1 flex h-5 w-5 shrink-0 items-center justify-center rounded border ${
                t.status === "done"
                  ? "bg-emerald-500/30 border-emerald-500 text-emerald-300"
                  : "border-neutral-600"
              }`}
            >
              {t.status === "done" ? <Check size={12} /> : null}
            </button>
            <div className="min-w-0 flex-1">
              <div
                className={
                  t.status === "done" ? "line-through text-neutral-500" : "text-neutral-100"
                }
              >
                {t.title}
              </div>
              {t.description && (
                <p className="mt-1 line-clamp-2 text-sm text-neutral-500">{t.description}</p>
              )}
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-neutral-500">
                <span>{t.project_name ?? "Sem projeto"}</span>
                <span className="flex items-center gap-1">
                  <CalendarDays size={13} /> {t.start_date} - {t.end_date}
                </span>
                {t.assignee_agent_id && (
                  <span>
                    {agents.data?.find((a) => a.id === t.assignee_agent_id)?.name ??
                      t.assignee_agent_id}
                  </span>
                )}
              </div>
            </div>
            <PriorityBadge priority={t.priority} />
            {t.status === "done" && (
              <button
                onClick={() => toggle.mutate({ id: t.id, status: "open" })}
                className="text-neutral-500 hover:text-sky-400"
                title="Reabrir"
              >
                <RotateCcw size={14} />
              </button>
            )}
            <button
              onClick={() => remove.mutate(t.id)}
              className="text-neutral-500 hover:text-red-400"
            >
              <Trash2 size={16} />
            </button>
          </li>
        ))}
        {tasks.data?.length === 0 && <li className="text-sm text-neutral-500">Nenhuma tarefa.</li>}
      </ul>
    </div>
  );
}
