import { useSyncExternalStore } from "react";
import type { VoiceEntity } from "./voiceGlossary";

export type InteractionState =
  | "booting"
  | "idle"
  | "armed"
  | "listening"
  | "transcribing"
  | "routing"
  | "generating"
  | "executing-tool"
  | "synthesizing"
  | "speaking"
  | "completed"
  | "retrying"
  | "error"
  | "offline";

export type InteractionEventName =
  | "voice_activation_started"
  | "microphone_ready"
  | "recording_started"
  | "recording_stopped"
  | "audio_blob_ready"
  | "transcription_request_started"
  | "transcription_first_result"
  | "transcription_completed"
  | "transcription_rejected"
  | "normalization_completed"
  | "intent_routing_started"
  | "intent_routing_completed"
  | "llm_request_started"
  | "provider_selected"
  | "first_token_received"
  | "llm_response_completed"
  | "tool_execution_started"
  | "tool_execution_completed"
  | "tts_request_started"
  | "first_audio_chunk_received"
  | "audio_playback_started"
  | "interaction_completed"
  | "interaction_failed";

export interface InteractionTimelineEvent {
  name: InteractionEventName;
  at: number;
  elapsed_ms: number;
  state: InteractionState;
  details?: Record<string, string | number | boolean | null>;
}

export interface InteractionTrace {
  correlation_id: string;
  source: "voice" | "text" | "clap" | "boot";
  state: InteractionState;
  started_at: number;
  original_transcript: string;
  normalized_transcript: string;
  entities: VoiceEntity[];
  interpreted_intent: string | null;
  confidence: number | null;
  internal_agent_id: string | null;
  model: string | null;
  provider: string | null;
  fallback_reason: string | null;
  error: string | null;
  timeline: InteractionTimelineEvent[];
  total_ms: number | null;
}

let currentTrace: InteractionTrace | null = null;
let snapshot: InteractionTrace | null = null;
const listeners = new Set<() => void>();

function clientId() {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `interaction-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function publish() {
  snapshot = currentTrace ? { ...currentTrace, timeline: [...currentTrace.timeline] } : null;
  listeners.forEach((listener) => listener());
}

export function startInteraction(
  source: InteractionTrace["source"],
  input?: { original?: string; normalized?: string; entities?: VoiceEntity[] }
) {
  const now = performance.now();
  currentTrace = {
    correlation_id: clientId(),
    source,
    state: source === "boot" ? "booting" : "armed",
    started_at: now,
    original_transcript: input?.original ?? "",
    normalized_transcript: input?.normalized ?? "",
    entities: input?.entities ?? [],
    interpreted_intent: null,
    confidence: null,
    internal_agent_id: null,
    model: null,
    provider: null,
    fallback_reason: null,
    error: null,
    timeline: [],
    total_ms: null,
  };
  publish();
  return currentTrace.correlation_id;
}

export function ensureInteraction(source: InteractionTrace["source"] = "voice") {
  if (
    !currentTrace ||
    currentTrace.total_ms !== null ||
    ["completed", "error", "offline"].includes(currentTrace.state)
  ) {
    return startInteraction(source);
  }
  return currentTrace.correlation_id;
}

export function updateInteraction(
  values: Partial<Omit<InteractionTrace, "correlation_id" | "timeline" | "started_at">>
) {
  if (!currentTrace) ensureInteraction();
  if (!currentTrace) return;
  currentTrace = { ...currentTrace, ...values };
  publish();
}

export function recordInteractionEvent(
  name: InteractionEventName,
  state: InteractionState,
  details?: InteractionTimelineEvent["details"]
) {
  if (!currentTrace) ensureInteraction();
  if (!currentTrace) return;
  const at = performance.now();
  currentTrace.state = state;
  currentTrace.timeline.push({
    name,
    at,
    elapsed_ms: Math.round(at - currentTrace.started_at),
    state,
    details,
  });
  if (name === "interaction_completed" || name === "interaction_failed") {
    currentTrace.total_ms = Math.round(at - currentTrace.started_at);
  }
  publish();
}

export function failInteraction(message: string, details?: InteractionTimelineEvent["details"]) {
  updateInteraction({ error: message });
  recordInteractionEvent("interaction_failed", "error", details);
  queueMicrotask(() => {
    if (currentTrace?.state === "error") {
      currentTrace.state = "idle";
      publish();
    }
  });
}

export function completeInteraction(details?: InteractionTimelineEvent["details"]) {
  recordInteractionEvent("interaction_completed", "completed", details);
  queueMicrotask(() => {
    if (currentTrace?.state === "completed") {
      currentTrace.state = "idle";
      publish();
    }
  });
}

export function cancelInteraction() {
  failInteraction("Operação cancelada pelo usuário.", { cancelled: true });
}

export function resetInteraction() {
  currentTrace = null;
  publish();
}

export function useInteractionDiagnostics() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => snapshot,
    () => null
  );
}

export const INTERACTION_TIMEOUTS_MS = {
  microphone: 5_000,
  transcription: 15_000,
  routing: 5_000,
  firstToken: 12_000,
  tool: 20_000,
  tts: 20_000,
} as const;
