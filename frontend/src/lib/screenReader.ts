// Leitura de tela: captura um frame via getDisplayMedia (permissão do
// SO/navegador) e envia ao backend para interpretação pelo agente ativo.
// O conteúdo capturado nunca é logado — apenas enviado ao endpoint protegido.

import { api } from "./api";

export class ScreenCaptureError extends Error {
  readonly code: "unsupported" | "permission-denied" | "capture-failed";

  constructor(code: ScreenCaptureError["code"], message: string) {
    super(message);
    this.code = code;
    this.name = "ScreenCaptureError";
  }
}

const MESSAGES = {
  unsupported: "Este navegador não suporta captura de tela. Use o Chrome ou Edge atualizados.",
  "permission-denied":
    "Permissão de captura de tela negada. Autorize o compartilhamento de tela quando o navegador pedir (ou clique no botão da câmera para tentar de novo).",
  "capture-failed": "Não consegui capturar a tela. Tente novamente.",
} as const;

function toCaptureError(err: unknown): ScreenCaptureError {
  if (err instanceof ScreenCaptureError) return err;
  if (
    err instanceof DOMException &&
    (err.name === "NotAllowedError" || err.name === "SecurityError")
  ) {
    return new ScreenCaptureError("permission-denied", MESSAGES["permission-denied"]);
  }
  return new ScreenCaptureError("capture-failed", MESSAGES["capture-failed"]);
}

async function grabFrameAsJpegBase64(stream: MediaStream): Promise<string> {
  const video = document.createElement("video");
  video.srcObject = stream;
  video.muted = true;
  await video.play();
  // Pequena espera para o primeiro frame estar disponível.
  await new Promise((resolve) => setTimeout(resolve, 150));

  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth || 1280;
  canvas.height = video.videoHeight || 720;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new ScreenCaptureError("capture-failed", MESSAGES["capture-failed"]);
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

  const dataUrl = canvas.toDataURL("image/jpeg", 0.8);
  return dataUrl.split(",")[1] ?? "";
}

export type CaptureFn = () => Promise<string>;

/** Captura um frame da tela como JPEG base64. Lança ScreenCaptureError. */
export async function captureScreenFrame(): Promise<string> {
  const mediaDevices = navigator.mediaDevices;
  if (!mediaDevices?.getDisplayMedia) {
    throw new ScreenCaptureError("unsupported", MESSAGES.unsupported);
  }
  let stream: MediaStream | null = null;
  try {
    stream = await mediaDevices.getDisplayMedia({ video: true, audio: false });
    return await grabFrameAsJpegBase64(stream);
  } catch (err) {
    throw toCaptureError(err);
  } finally {
    stream?.getTracks().forEach((track) => track.stop());
  }
}

/**
 * Fluxo completo: captura a tela e pede a descrição ao agente informado.
 * `capture` é injetável para testes (CI sem acesso real ao SO).
 */
export async function readScreenWithAgent(
  agentId: string,
  question?: string,
  capture: CaptureFn = captureScreenFrame
): Promise<string> {
  const imageBase64 = await capture();
  if (!imageBase64) {
    throw new ScreenCaptureError("capture-failed", MESSAGES["capture-failed"]);
  }
  const result = await api.describeScreen({
    image_base64: imageBase64,
    media_type: "image/jpeg",
    agent_id: agentId,
    question: question ?? null,
  });
  return result.description;
}
