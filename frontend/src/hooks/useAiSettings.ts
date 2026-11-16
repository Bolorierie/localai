"use client";

import { useCallback, useEffect, useState } from "react";
import { describeError, getModels, getSettings, removeApiKey, saveApiKey, updateSettings } from "@/lib/api";
import type { AppSettings, ModelList, ModelOption } from "@/lib/types";

/** Which AI answers, internet access, and API keys. onChange runs after anything changes (to refresh health). */
export function useAiSettings(onChange: () => void) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [models, setModels] = useState<ModelList | null>(null);
  const [loadingModels, setLoadingModels] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshModels = useCallback(async () => {
    setLoadingModels(true);
    try {
      setModels(await getModels());
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoadingModels(false);
    }
  }, []);

  const refresh = useCallback(async () => {
    try {
      setSettings(await getSettings());
      setError(null);
    } catch (err) {
      setError(describeError(err));
    }
    await refreshModels();
  }, [refreshModels]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function apply(change: () => Promise<AppSettings>, reloadModels = false): Promise<boolean> {
    setError(null);
    try {
      setSettings(await change());
      onChange();
      if (reloadModels) await refreshModels();
      return true;
    } catch (err) {
      setError(describeError(err));
      return false;
    }
  }

  return {
    settings,
    models,
    loadingModels,
    error,
    refresh,
    refreshModels,
    choose: (option: ModelOption) =>
      apply(() => updateSettings({ provider: option.provider, model: option.id }), true),
    setInternet: (internet: boolean) => apply(() => updateSettings({ internet })),
    saveKey: (name: string, key: string) => apply(() => saveApiKey(name, key), true),
    removeKey: (name: string) => apply(() => removeApiKey(name), true),
  };
}

export type AiSettings = ReturnType<typeof useAiSettings>;
