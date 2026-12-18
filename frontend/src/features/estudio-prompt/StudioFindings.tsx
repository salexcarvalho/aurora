import type { StudioFinding, StudioFindingGroups } from "../../types/estudio";
import { BTN_GHOST, SECTION_TITLE } from "./studioUi";

interface GroupProps {
  title: string;
  items: StudioFinding[];
  onAnswer?: (question: string) => void;
}

function FindingGroup({ title, items, onAnswer }: Readonly<GroupProps>) {
  if (items.length === 0) return null;
  return (
    <section aria-label={title} className="space-y-1.5">
      <h4 className={SECTION_TITLE}>
        {title} ({items.length})
      </h4>
      <ul className="space-y-2">
        {items.map((item, index) => (
          <li
            key={`${index}-${item.text}`}
            className="rounded-lg border border-[#16294a] bg-[#081022]/60 px-3 py-2 text-sm text-[#dbe7ff]"
          >
            <p className="whitespace-pre-wrap break-words">{item.text}</p>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-[#9fb3d6]">
              {item.role && (
                <span className="rounded-full border border-[#24406b] px-2 py-0.5">
                  {item.role}
                </span>
              )}
              {item.rule && (
                <span className="rounded-full border border-cyan-400/30 px-2 py-0.5 text-cyan-200">
                  Karpathy: {item.rule}
                </span>
              )}
              {onAnswer && (
                <button
                  type="button"
                  className={BTN_GHOST}
                  aria-label={`Responder: ${item.text}`}
                  onClick={() => onAnswer(item.text)}
                >
                  Responder
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export interface StudioFindingsProps {
  groups: StudioFindingGroups;
  onAnswer: (question: string) => void;
}

/** Apontamentos da squad: lacunas, riscos e perguntas abertas (+ premissas recolhidas). */
export function StudioFindings({ groups, onAnswer }: Readonly<StudioFindingsProps>) {
  const total = groups.gaps.length + groups.risks.length + groups.openQuestions.length;
  return (
    <section aria-labelledby="studio-findings-title" className="space-y-3">
      <h3 id="studio-findings-title" className={SECTION_TITLE}>
        Apontamentos da squad
      </h3>
      {total === 0 && <p className="text-sm text-[#9fb3d6]">A squad não apontou pendências.</p>}
      <FindingGroup title="Lacunas" items={groups.gaps} />
      <FindingGroup title="Riscos" items={groups.risks} />
      <FindingGroup title="Perguntas abertas" items={groups.openQuestions} onAnswer={onAnswer} />
      {groups.assumptions.length > 0 && (
        <details className="text-sm text-[#9fb3d6]">
          <summary className="cursor-pointer select-none">
            Premissas assumidas ({groups.assumptions.length})
          </summary>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {groups.assumptions.map((item, index) => (
              <li key={`${index}-${item.text}`}>{item.text}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
