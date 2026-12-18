import { useCallback, useEffect, useState } from "react";
import {
  loadVoicePreferences,
  saveVoicePreferences,
  VOICE_PREFERENCES_EVENT,
  type VoicePreferences,
} from "./voiceIdentity";

export function useVoicePreferences() {
  const [preferences, setPreferencesState] = useState(loadVoicePreferences);

  useEffect(() => {
    const refresh = () => setPreferencesState(loadVoicePreferences());
    window.addEventListener(VOICE_PREFERENCES_EVENT, refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener(VOICE_PREFERENCES_EVENT, refresh);
      window.removeEventListener("storage", refresh);
    };
  }, []);

  const updatePreferences = useCallback((patch: Partial<VoicePreferences>) => {
    const next = { ...loadVoicePreferences(), ...patch };
    saveVoicePreferences(next);
    setPreferencesState(next);
  }, []);

  return [preferences, updatePreferences] as const;
}
