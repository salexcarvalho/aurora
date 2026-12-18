import { useId } from "react";
import { Rocket } from "lucide-react";
import { ROUTES } from "../../config/routes";
import type { StudioLaunchOptions, StudioLaunchPreviewBody } from "../../types/estudio";
import {
  ideBlockReason,
  isCorp,
  runStateLabel,
  vscodeTargetLabel,
  worktreeBlockReason,
} from "./launchModel";
import { useStudioLaunch, type StudioLaunchController } from "./useStudioLaunch";
import { ALERT_BOX, BTN_GHOST, BTN_PRIMARY, FIELD, HINT, LABEL, SECTION_TITLE } from "./studioUi";

const CHECK = "flex items-center gap-2 text-sm text-[#dbe7ff]";
const PANEL = "space-y-3 rounded-lg border border-[#16294a] bg-[#081022]/60 p-3";
const IDE_NAMES = { orca: "Orca", vscode: "VS Code" } as const;

function ProjectSelect({
  options,
  value,
  onChange,
}: Readonly<{ options: StudioLaunchOptions; value: string; onChange: (id: string) => void }>) {
  const id = useId();
  const suggested = new Set(options.suggested_projects.map((item) => item.id));
  const others = options.projects.filter((item) => !suggested.has(item.id));
  return (
    <div>
      <label htmlFor={id} className={LABEL}>
        Projeto
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={FIELD}
      >
        <option value="">Escolha o projeto</option>
        {options.suggested_projects.length > 0 && (
          <optgroup label="Sugeridos pela descrição">
            {options.suggested_projects.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </optgroup>
        )}
        <optgroup label="Catálogo">
          {others.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </optgroup>
      </select>
    </div>
  );
}

function IdeChoice({ controller }: Readonly<{ controller: StudioLaunchController }>) {
  const { options, selection } = controller;
  if (!options.data || !selection) return null;
  const data = options.data;
  return (
    <fieldset className="space-y-1.5">
      <legend className={LABEL}>IDE</legend>
      {(["orca", "vscode"] as const).map((ide) => {
        const reason = ideBlockReason(data, selection.project, ide);
        const hintId = `studio-ide-${ide}-reason`;
        return (
          <div key={ide}>
            <label className={CHECK}>
              <input
                type="radio"
                name="studio-ide"
                value={ide}
                checked={selection.ide === ide}
                disabled={reason !== null}
                aria-describedby={reason ? hintId : undefined}
                onChange={() => controller.setIde(ide)}
              />
              {IDE_NAMES[ide]}
              {selection.project?.default_ide === ide && (
                <span className={HINT}>(padrão do projeto)</span>
              )}
            </label>
            {reason && (
              <p id={hintId} className={`${HINT} ml-6`}>
                {reason}
              </p>
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

function OrcaFacts({ body }: Readonly<{ body: StudioLaunchPreviewBody }>) {
  return (
    <>
      <dt>Base</dt>
      <dd>{body.base_branch}</dd>
      <dt>Branch</dt>
      <dd>
        <code>{body.branch_pattern}</code> (worktree nova)
      </dd>
      <dt>Modelo</dt>
      <dd>{body.executor_model}</dd>
    </>
  );
}

function vscodeOpenLabel(body: StudioLaunchPreviewBody): string {
  if (body.new_worktree) return "a worktree nova, em .claude/worktrees do projeto";
  return body.use_workspace ? ".code-workspace do projeto (se existir)" : "a pasta do projeto";
}

function VscodeFacts({ body }: Readonly<{ body: StudioLaunchPreviewBody }>) {
  return (
    <>
      <dt>Abrir</dt>
      <dd>{vscodeOpenLabel(body)}</dd>
      {body.new_worktree && (
        <>
          <dt>Base</dt>
          <dd>{body.base_branch} (sem push)</dd>
          <dt>Branch</dt>
          <dd>
            <code>{body.branch_pattern}</code>
          </dd>
        </>
      )}
      {body.command && (
        <>
          <dt>Comando</dt>
          <dd>
            <code>{body.command}</code>
          </dd>
        </>
      )}
    </>
  );
}

function PreviewPanel({
  body,
  launchHash,
}: Readonly<{ body: StudioLaunchPreviewBody; launchHash: string }>) {
  return (
    <section aria-label="Prévia do lançamento" className={PANEL}>
      <p className="text-sm text-[#dbe7ff]">{body.summary}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-[#9fb3d6]">
        <dt>Projeto</dt>
        <dd>{body.project.name}</dd>
        {body.ide === "vscode" ? <VscodeFacts body={body} /> : <OrcaFacts body={body} />}
        <dt>{body.ide === "vscode" ? "Mensagem" : "Prompt"}</dt>
        <dd>
          {body.prompt_len} caracteres · hash {body.prompt_hash.slice(0, 12)}
        </dd>
        <dt>Lançamento</dt>
        <dd>hash {launchHash.slice(0, 12)}</dd>
      </dl>
      {body.acceptance_criteria.length > 0 && (
        <div>
          <h4 className={SECTION_TITLE}>Critérios de aceite</h4>
          <ul className="list-disc space-y-0.5 pl-5 text-xs text-[#dbe7ff]">
            {body.acceptance_criteria.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <h4 className={SECTION_TITLE}>
          {body.ide === "vscode" ? "O que a Aurora faz e não faz" : "Proibido ao executor"}
        </h4>
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-[#dbe7ff]">
          {body.prohibitions.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </div>
      {body.warnings.map((warning) => (
        <p key={warning} role="status" className={ALERT_BOX}>
          {warning}
        </p>
      ))}
      {!body.execution_enabled && (
        <p role="alert" className={ALERT_BOX}>
          A execução está desligada neste ambiente (AURORA_SESSION_EXECUTION_ENABLED). O prompt
          aprovado continua disponível para copiar.
        </p>
      )}
    </section>
  );
}

function VscodeOutcome({ controller }: Readonly<{ controller: StudioLaunchController }>) {
  const { launched, selection } = controller;
  if (launched?.kind !== "vscode") return null;
  const { target, workspace, reused, branch } = launched.vscode;
  return (
    <div
      role="status"
      className="space-y-1 rounded-lg border border-emerald-400/30 bg-emerald-400/10 p-3 text-sm text-emerald-100"
    >
      <p className="font-medium">
        {reused ? "VS Code já aberto para esta prévia." : "VS Code aberto."} O prompt está no campo
        do Claude Code, sem ter sido enviado.
      </p>
      <p className="text-xs">
        Abri {vscodeTargetLabel(target, workspace)}
        {selection?.project ? ` de ${selection.project.name}` : ""}
        {target === "worktree" && branch ? (
          <>
            {" "}
            (branch <code>{branch}</code>, sem push)
          </>
        ) : null}
        . Revise a mensagem e aperte Enter. Para abrir de novo, gere uma nova prévia.
      </p>
    </div>
  );
}

function LaunchOutcome({ controller }: Readonly<{ controller: StudioLaunchController }>) {
  const { launched, run } = controller;
  if (launched?.kind === "vscode") return <VscodeOutcome controller={controller} />;
  if (launched?.kind !== "orca") return null;
  return (
    <div
      role="status"
      className="space-y-1 rounded-lg border border-emerald-400/30 bg-emerald-400/10 p-3 text-sm text-emerald-100"
    >
      <p className="font-medium">
        Execução no Orca: {run ? runStateLabel(run.state) : "despachada"}.
      </p>
      <p className="text-xs">
        Branch <code>{run?.branch ?? launched.orca.branch}</code>. O retorno do subagente chega como
        handoff para a sua revisão; acompanhe e feche a tarefa em{" "}
        <a href={ROUTES.sessoes} className="underline">
          Sessões
        </a>
        .
      </p>
    </div>
  );
}

function confirmHint(body: StudioLaunchPreviewBody | undefined): string {
  if (body?.ide !== "vscode") {
    return "Um clique cria a tarefa, emite a aprovação de uso único e executa no Orca. Push, merge, deploy e exclusão continuam proibidos.";
  }
  return body.new_worktree
    ? "Um clique cria a worktree nova (sem push), abre o VS Code nela (duas aprovações R2 de uso único) e deixa o prompt no Claude Code. Nada é enviado: você aperta Enter."
    : "Um clique abre o VS Code (aprovação R2 de uso único) e deixa o prompt no Claude Code. Nada é enviado: você aperta Enter.";
}

function ConfirmBar({ controller }: Readonly<{ controller: StudioLaunchController }>) {
  const { preview, blockReason } = controller;
  const ready = preview.data !== undefined && controller.launched === null;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={controller.requestPreview}
          disabled={blockReason !== null || preview.isPending || controller.confirming}
          className={BTN_GHOST}
        >
          {preview.data ? "Atualizar prévia" : "Ver prévia"}
        </button>
        {ready && preview.data && (
          <button
            type="button"
            onClick={controller.confirm}
            disabled={controller.confirming || !preview.data.preview.execution_enabled}
            className={BTN_PRIMARY}
          >
            <Rocket size={14} aria-hidden="true" />
            {controller.confirming ? "Executando..." : "Aprovar e executar"}
          </button>
        )}
      </div>
      {blockReason && controller.options.data && <p className={HINT}>{blockReason}</p>}
      {ready && <p className={HINT}>{confirmHint(preview.data?.preview)}</p>}
    </div>
  );
}

function UsIdField({ controller }: Readonly<{ controller: StudioLaunchController }>) {
  const id = useId();
  const { selection, options } = controller;
  if (!selection || !options.data) return null;
  const candidates = options.data.us_candidates;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className={LABEL}>
        ID da User Story (Azure DevOps)
      </label>
      <input
        id={id}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        value={selection.usText}
        disabled={selection.usLater}
        onChange={(event) => controller.setUsText(event.target.value)}
        placeholder="ex.: 2048"
        className={FIELD}
      />
      {candidates.length > 0 && (
        <ul aria-label="Atividades da sprint" className="flex flex-wrap gap-1.5">
          {candidates.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                title={`${item.type} · ${item.state}`}
                onClick={() => controller.setUsText(String(item.id))}
                className={BTN_GHOST}
              >
                #{item.id} {item.title}
              </button>
            </li>
          ))}
        </ul>
      )}
      <label className={CHECK}>
        <input
          type="checkbox"
          checked={selection.usLater}
          onChange={(event) => controller.setUsLater(event.target.checked)}
        />
        Informar depois (a skill do plugin pergunta o ID)
      </label>
    </div>
  );
}

function VscodeOptions({ controller }: Readonly<{ controller: StudioLaunchController }>) {
  const { selection } = controller;
  if (selection?.ide !== "vscode") return null;
  return (
    <>
      <label className={CHECK}>
        <input
          type="checkbox"
          checked={selection.workspace && !selection.worktree}
          disabled={selection.worktree}
          onChange={(event) => controller.setWorkspace(event.target.checked)}
        />
        Abrir o .code-workspace do projeto (se existir)
      </label>
      {isCorp(selection.project) && <UsIdField controller={controller} />}
    </>
  );
}

function WorktreeOption({ controller }: Readonly<{ controller: StudioLaunchController }>) {
  const { selection } = controller;
  const blocked = worktreeBlockReason(selection?.project ?? null);
  if (selection?.ide !== "vscode") {
    return (
      <label className={CHECK}>
        <input type="checkbox" checked disabled readOnly />
        Abrir worktree nova (único modo no Orca)
      </label>
    );
  }
  return (
    <div>
      <label className={CHECK}>
        <input
          type="checkbox"
          checked={selection.worktree}
          disabled={blocked !== null || selection.project === null}
          aria-describedby={blocked ? "studio-worktree-reason" : undefined}
          onChange={(event) => controller.setWorktree(event.target.checked)}
        />
        Criar worktree nova e abrir o VS Code nela (sem push)
      </label>
      {blocked && (
        <p id="studio-worktree-reason" className={`${HINT} ml-6`}>
          Sem worktree nova: {blocked}
        </p>
      )}
    </div>
  );
}

interface AdaptProps {
  onAdapt: (projectId: string) => void;
  disabled: boolean;
}

/** Projeto Corp escolhido e prompt aprovado fora do modo Corp: oferece a rodada curta de adaptação (D-08). */
function CorpAdapt({
  controller,
  adapt,
}: Readonly<{ controller: StudioLaunchController; adapt: AdaptProps }>) {
  const { options, selection } = controller;
  if (!options.data || !selection?.project || !isCorp(selection.project)) return null;
  if (options.data.approved_corp) return null;
  const projectId = selection.project.id;
  return (
    <div role="status" className={`${ALERT_BOX} space-y-2`}>
      <p>
        Este prompt foi escrito antes de escolher o projeto Corp. Adapte-o ao formato da esteira
        (objetivo, restrições, riscos e [DÚVIDA], sem critérios inventados): só o Opus roda, leva de
        20 a 40 s, e você aprova o texto adaptado de novo antes de lançar.
      </p>
      <button
        type="button"
        onClick={() => adapt.onAdapt(projectId)}
        disabled={adapt.disabled || controller.confirming}
        className={BTN_GHOST}
      >
        Adaptar ao formato Corp
      </button>
    </div>
  );
}

function LaunchBody({
  controller,
  adapt,
}: Readonly<{ controller: StudioLaunchController; adapt: AdaptProps }>) {
  const { options, selection, preview } = controller;
  if (options.isPending) return <p className={HINT}>Carregando opções de lançamento...</p>;
  if (!options.data || !selection) {
    return (
      <p role="alert" className={ALERT_BOX}>
        Não consegui carregar as opções de lançamento.
      </p>
    );
  }
  const locked = controller.launched !== null;
  return (
    <div className="space-y-3">
      <fieldset disabled={locked || controller.confirming} className="space-y-3">
        <ProjectSelect
          options={options.data}
          value={selection.projectId}
          onChange={controller.setProject}
        />
        <WorktreeOption controller={controller} />
        <IdeChoice controller={controller} />
        <VscodeOptions controller={controller} />
        {!isCorp(selection.project) && (
          <label className={CHECK}>
            <input
              type="checkbox"
              checked={selection.speckit}
              onChange={(event) => controller.setSpeckit(event.target.checked)}
            />
            Usar Spec Kit
          </label>
        )}
      </fieldset>
      {isCorp(selection.project) && (
        <p className={HINT}>
          Projeto Corp: o Orca é recusado (R3). O VS Code abre o projeto e deixa o comando
          /corp-work-item pronto no Claude Code; a esteira do plugin (spec, plan, exec, test,
          PR) conduz o trabalho, com os gates dela.
        </p>
      )}
      {!locked && <CorpAdapt controller={controller} adapt={adapt} />}
      {preview.data && !locked && (
        <PreviewPanel body={preview.data.preview} launchHash={preview.data.launch_hash} />
      )}
      {controller.failure && (
        <p role="alert" className={ALERT_BOX}>
          {controller.failure}
        </p>
      )}
      {!locked && <ConfirmBar controller={controller} />}
      <LaunchOutcome controller={controller} />
    </div>
  );
}

export interface StudioLaunchProps {
  sessionId: string;
  promptHash: string;
  /** Pede a rodada `corp_adapt` para o projeto Corp escolhido. */
  onAdapt: (projectId: string) => void;
  /** Bloqueia a adaptação (rodada em andamento ou limite de rodadas). */
  adaptDisabled: boolean;
}

/** Escolha de projeto, worktree e IDE e o gesto "Aprovar e executar" (só depois da aprovação do prompt). */
export function StudioLaunch({
  sessionId,
  promptHash,
  onAdapt,
  adaptDisabled,
}: Readonly<StudioLaunchProps>) {
  const controller = useStudioLaunch({ sessionId, promptHash });
  return (
    <section
      aria-labelledby="studio-launch-title"
      className="space-y-3 border-t border-[#16294a] pt-4"
    >
      <h3 id="studio-launch-title" className={SECTION_TITLE}>
        Lançar execução
      </h3>
      <LaunchBody controller={controller} adapt={{ onAdapt, disabled: adaptDisabled }} />
    </section>
  );
}
