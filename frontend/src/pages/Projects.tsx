import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, Plus } from "lucide-react";
import { api } from "../lib/api";
import { PriorityBadge } from "../components/badges";
import type { Priority, ProjectStatus } from "../types";

export function ProjectsPage() {
  const qc = useQueryClient();
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const [name, setName] = useState("");
  const [priority, setPriority] = useState<Priority>("medium");

  const create = useMutation({
    mutationFn: () => api.createProject({ name, priority, status: "active" }),
    onSuccess: () => {
      setName("");
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });
  const update = useMutation({
    mutationFn: (v: { id: string; status: ProjectStatus }) =>
      api.updateProject(v.id, { status: v.status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteProject(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });

  return (
    <div className="space-y-6 max-w-3xl">
      <header>
        <h1 className="text-2xl font-bold">Projetos</h1>
      </header>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate();
        }}
        className="flex gap-2"
      >
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Novo projeto…"
          className="flex-1 bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm outline-none focus:border-sky-600"
        />
        <select
          value={priority}
          onChange={(e) => setPriority(e.target.value as Priority)}
          className="bg-neutral-900/60 border border-neutral-800 rounded-lg px-3 py-2 text-sm"
        >
          <option value="high">alta</option>
          <option value="medium">média</option>
          <option value="low">baixa</option>
        </select>
        <button className="flex items-center gap-1 bg-sky-500/20 ring-1 ring-sky-500/40 text-sky-200 px-3 rounded-lg text-sm">
          <Plus size={16} /> Criar
        </button>
      </form>
      {create.isError && <p className="text-xs text-red-400">{(create.error as Error).message}</p>}

      <ul className="space-y-2">
        {projects.data?.map((p) => (
          <li
            key={p.id}
            className="flex items-center gap-3 rounded-xl border border-neutral-800 bg-neutral-900/50 px-4 py-3"
          >
            <div className="flex-1">
              <div className="flex items-center gap-2">
                <span className="font-medium">{p.name}</span>
                <PriorityBadge priority={p.priority} />
              </div>
              {p.next_action && <div className="text-xs text-neutral-500">{p.next_action}</div>}
            </div>
            <select
              value={p.status}
              onChange={(e) => update.mutate({ id: p.id, status: e.target.value as ProjectStatus })}
              className="bg-neutral-800/60 border border-neutral-700 rounded-lg px-2 py-1 text-xs"
            >
              <option value="active">ativo</option>
              <option value="planning">planejamento</option>
              <option value="idea">ideia</option>
              <option value="mvp">mvp</option>
            </select>
            <button
              onClick={() => remove.mutate(p.id)}
              className="text-neutral-500 hover:text-red-400"
            >
              <Trash2 size={16} />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
