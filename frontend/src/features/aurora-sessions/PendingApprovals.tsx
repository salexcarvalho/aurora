import type { AuroraSessionTask } from "../../types/aurora";
import { BUTTON } from "./ui";

export const taskDomId = (taskId: string) => `session-task-${taskId}`;

function goToTask(taskId: string) {
  const element = document.getElementById(taskDomId(taskId));
  element?.scrollIntoView?.({ block: "center" });
  element?.focus();
}

/** Destaque no topo da sessão: tarefas com ação sensível que aguardam decisão humana. */
export function PendingApprovalsBanner({ tasks }: { tasks: AuroraSessionTask[] }) {
  const pending = tasks.filter((task) => task.status === "pending_approval");
  if (pending.length === 0) return null;

  return (
    <section
      aria-label="Aprovações pendentes"
      className="rounded-xl border-2 border-amber-400/70 bg-amber-500/10 p-4"
    >
      <h2 className="text-base font-semibold text-amber-100">
        Aprovações pendentes ({pending.length})
      </h2>
      <p className="mt-1 text-xs text-amber-100/80">
        Estas tarefas têm ação sensível (push, merge, deploy, exclusão, PR ou externa). Sem a sua
        decisão elas não podem ser despachadas (409).
      </p>
      <ul className="mt-3 space-y-2">
        {pending.map((task) => (
          <li key={task.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="text-slate-100">
              {task.objective}
              {task.sensitive_actions.length > 0 && (
                <span className="ml-2 text-xs text-amber-200">
                  ({task.sensitive_actions.join(", ")})
                </span>
              )}
            </span>
            <button
              type="button"
              className={BUTTON}
              aria-label={`Ir para a tarefa: ${task.objective}`}
              onClick={() => goToTask(task.id)}
            >
              Ir para a decisão
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
