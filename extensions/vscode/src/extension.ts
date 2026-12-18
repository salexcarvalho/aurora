import * as vscode from "vscode";
import { AuthService, REFRESH_SECRET_KEY } from "./auth";
import { parseBaseUrl } from "./baseUrl";
import { HttpClient } from "./http";
import { SafeLogger } from "./log";
import { StudioFeature } from "./studioUi";
import {
  CMD_LOGIN,
  CMD_LOGOUT,
  CMD_RECONNECT,
  CMD_SHOW_LOG,
  describeError,
  isOfflineError,
  statusView,
  type StatusModel,
} from "./status";

const CONFIG_SECTION = "aurora";
const CONFIG_BASE_URL = "baseUrl";
const DEFAULT_BASE_URL = "http://127.0.0.1:8091";
const OPEN_SETTINGS = "Abrir configurações";

function readBaseUrl(): string {
  return vscode.workspace.getConfiguration(CONFIG_SECTION).get<string>(CONFIG_BASE_URL, DEFAULT_BASE_URL);
}

class Controller {
  private model: StatusModel = { kind: "signed_out" };

  constructor(
    private readonly auth: AuthService,
    private readonly log: SafeLogger,
    private readonly channel: vscode.OutputChannel,
    private readonly item: vscode.StatusBarItem,
    private readonly onModel: (model: StatusModel) => void,
  ) {
    this.render();
  }

  private render(): void {
    const view = statusView(this.model);
    this.item.text = view.text;
    this.item.tooltip = view.tooltip;
    this.item.command = view.command;
    this.item.show();
  }

  private set(model: StatusModel): void {
    this.model = model;
    this.render();
    this.onModel(model);
  }

  showLog(): void {
    this.channel.show(true);
  }

  /** Tenta retomar a sessão guardada; falha de rede mantém o segredo. */
  async reconnect(): Promise<void> {
    this.set({ kind: "connecting" });
    try {
      const user = await this.auth.restore();
      this.set({ kind: "connected", name: user.name });
    } catch (error) {
      this.set(isOfflineError(error) ? { kind: "offline" } : { kind: "signed_out" });
      this.log.info("auth.restore.failed", { offline: isOfflineError(error) });
    }
  }

  async login(): Promise<void> {
    if (!vscode.workspace.isTrusted) {
      void vscode.window.showWarningMessage("Aurora: o login fica desabilitado em workspace não confiável.");
      return;
    }
    let origin: string;
    try {
      origin = parseBaseUrl(readBaseUrl()).origin;
    } catch (error) {
      await this.offerSettings(describeError(error));
      return;
    }
    const credentials = await this.askCredentials(origin);
    if (!credentials) {
      return;
    }
    await this.submit(credentials.email, credentials.password, origin);
  }

  private async askCredentials(origin: string): Promise<{ email: string; password: string } | undefined> {
    const email = await vscode.window.showInputBox({
      title: `Aurora: entrar em ${origin}`,
      prompt: "E-mail",
      ignoreFocusOut: true,
      validateInput: (value) => (value.trim() === "" ? "Informe o e-mail." : undefined),
    });
    if (email === undefined) {
      return undefined;
    }
    const password = await vscode.window.showInputBox({
      title: `Aurora: entrar em ${origin}`,
      prompt: "Senha (não é guardada)",
      password: true,
      ignoreFocusOut: true,
      validateInput: (value) => (value === "" ? "Informe a senha." : undefined),
    });
    return password === undefined ? undefined : { email, password };
  }

  /** `origin` é a mesma mostrada no prompt: o login é recusado se aurora.baseUrl mudou desde então. */
  private async submit(email: string, password: string, origin: string): Promise<void> {
    const previous = this.model;
    this.set({ kind: "connecting" });
    try {
      const user = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "Aurora: entrando" },
        () => this.auth.login(email, password, origin),
      );
      this.set({ kind: "connected", name: user.name });
      void vscode.window.showInformationMessage(`Aurora: conectado como ${user.name}.`);
    } catch (error) {
      this.set(this.modelAfterFailedLogin(previous));
      this.log.info("auth.login.error", { offline: isOfflineError(error) });
      void vscode.window.showErrorMessage(`Aurora: ${describeError(error)}`);
    }
  }

  /** Login que falha não derruba a sessão ativa: a verdade é o estado do AuthService. */
  private modelAfterFailedLogin(previous: StatusModel): StatusModel {
    const user = this.auth.user;
    if (user) {
      return { kind: "connected", name: user.name };
    }
    return previous.kind === "offline" ? previous : { kind: "signed_out" };
  }

  async logout(): Promise<void> {
    const { revoked } = await this.auth.logout();
    this.set({ kind: "signed_out" });
    void vscode.window.showInformationMessage(
      revoked ? "Aurora: sessão encerrada." : "Aurora: sessão local apagada (não foi possível revogar no backend).",
    );
  }

  /** Outra janela apagou o segredo (logout): esta janela também sai. */
  onSecretRemoved(): void {
    this.auth.dropMemory();
    this.set({ kind: "signed_out" });
  }

  onBaseUrlChanged(): void {
    this.auth.dropMemory();
    void this.reconnect();
  }

  private async offerSettings(message: string): Promise<void> {
    const choice = await vscode.window.showErrorMessage(`Aurora: ${message}`, OPEN_SETTINGS);
    if (choice === OPEN_SETTINGS) {
      await vscode.commands.executeCommand("workbench.action.openSettings", `${CONFIG_SECTION}.${CONFIG_BASE_URL}`);
    }
  }
}

export function activate(context: vscode.ExtensionContext): void {
  const channel = vscode.window.createOutputChannel("Aurora Estúdio");
  const log = new SafeLogger(channel);
  const version = String(context.extension.packageJSON?.version ?? "0.0.0");
  const http = new HttpClient({ getBaseUrl: readBaseUrl, clientVersion: version });
  const auth = new AuthService({ http, secrets: context.secrets, getBaseUrl: readBaseUrl, log });
  const item = vscode.window.createStatusBarItem("aurora.status", vscode.StatusBarAlignment.Left, 0);
  item.name = "Aurora Estúdio";
  const studio = new StudioFeature({ http, auth, log });
  const controller = new Controller(auth, log, channel, item, (model) =>
    studio.onConnectionChange(model.kind === "connected"),
  );

  log.info("extension.activate", {
    version,
    vscode: vscode.version,
    remote: vscode.env.remoteName ?? "local",
    kind: vscode.ExtensionKind[context.extension.extensionKind],
    trusted: vscode.workspace.isTrusted,
  });

  context.subscriptions.push(
    channel,
    item,
    ...studio.register(),
    vscode.commands.registerCommand(CMD_LOGIN, () => controller.login()),
    vscode.commands.registerCommand(CMD_LOGOUT, () => controller.logout()),
    vscode.commands.registerCommand(CMD_SHOW_LOG, () => controller.showLog()),
    vscode.commands.registerCommand(CMD_RECONNECT, () => controller.reconnect()),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration(`${CONFIG_SECTION}.${CONFIG_BASE_URL}`)) {
        controller.onBaseUrlChanged();
      }
    }),
    context.secrets.onDidChange(async (event) => {
      try {
        if (event.key === REFRESH_SECRET_KEY && (await context.secrets.get(REFRESH_SECRET_KEY)) === undefined) {
          controller.onSecretRemoved();
        }
      } catch {
        log.info("secrets.change.failed");
      }
    }),
  );

  void controller.reconnect();
}
