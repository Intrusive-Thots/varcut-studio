"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "./api";
import type {
  Category,
  Health,
  Job,
  ProviderConfig,
  RenderAudioSettings,
  RenderVideoSettings,
  RuntimeMode,
  VariableEdit,
} from "./types";

const LAST_JOB_KEY = "varcut_last_job_id";

const DEFAULT_VIDEO_SETTINGS: RenderVideoSettings = {
  resolution: "720p",
  quality: "balanced",
  motion_strength: 0.85,
  scene_prompt: "",
  seed: 424242,
  seed_locked: true,
};

const DEFAULT_AUDIO_SETTINGS: RenderAudioSettings = {
  mode: "keep",
  separate_stems: true,
  edited_script: "",
  segments: [],
  voice: "af_heart",
  music_layer_url: null,
  dialogue_volume: 1.0,
  background_volume: 0.8,
  music_volume: 0.5,
  pitch_semitones: 0,
  reverb: "none",
};

type PendingVariablePatch = {
  label?: string;
  category?: Category;
  edit?: Partial<VariableEdit>;
};

export function useStudio() {
  const [health, setHealth] = useState<Health | null>(null);
  const [workerOnline, setWorkerOnline] = useState<boolean>(true);
  const [job, setJob] = useState<Job | null>(null);
  const [recentJobs, setRecentJobs] = useState<Job[]>([]);
  const [selectedVarId, setSelectedVarId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"edit" | "compare">("edit");
  const [compareSplit, setCompareSplit] = useState<number>(50);
  const [uploading, setUploading] = useState(false);
  const [addingPoint, setAddingPoint] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [videoSettings, setVideoSettings] = useState<RenderVideoSettings>(
    DEFAULT_VIDEO_SETTINGS
  );
  const [audioSettings, setAudioSettings] = useState<RenderAudioSettings>(
    DEFAULT_AUDIO_SETTINGS
  );

  const patchTimers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const pendingPatches = useRef<Record<string, PendingVariablePatch>>({});
  const unsubRef = useRef<(() => void) | null>(null);
  const prevStatusRef = useRef<string | null>(null);

  const refreshHealth = useCallback(async (): Promise<boolean> => {
    try {
      const h = await api.getHealth();
      setHealth(h);
      setWorkerOnline(true);
      return true;
    } catch {
      setWorkerOnline(false);
      return false;
    }
  }, []);

  const refreshJobs = useCallback(async () => {
    try {
      const jobs = await api.listJobs();
      setRecentJobs(jobs);
    } catch {
      // ignore offline polling errors
    }
  }, []);

  const clearPendingPatches = useCallback(() => {
    Object.values(patchTimers.current).forEach(clearTimeout);
    for (const k of Object.keys(patchTimers.current)) delete patchTimers.current[k];
    for (const k of Object.keys(pendingPatches.current)) delete pendingPatches.current[k];
  }, []);

  const flushPendingPatches = useCallback(async (jobId: string) => {
    const entries = Object.entries(pendingPatches.current);
    clearPendingPatches();
    if (entries.length === 0) return;
    await Promise.all(
      entries.map(([varId, patch]) => api.patchVariable(jobId, varId, patch))
    );
  }, [clearPendingPatches]);

  const watchJobStatus = useCallback(
    (jobId: string) => {
      if (unsubRef.current) {
        unsubRef.current();
        unsubRef.current = null;
      }
      unsubRef.current = api.subscribeJobStatus(
        jobId,
        (updated) => {
          setJob(updated);
          if (updated.variables.length > 0) {
            setSelectedVarId((prev) =>
              prev && updated.variables.some((v) => v.id === prev)
                ? prev
                : updated.variables[0].id
            );
          }
          if (
            prevStatusRef.current === "rendering" &&
            updated.status === "done" &&
            updated.output_url
          ) {
            setActiveTab("compare");
          }
          if (updated.status === "ready" || updated.status === "done") {
            void refreshJobs();
          }
          prevStatusRef.current = updated.status;
        },
        (msg) => setErrorBanner(msg)
      );
    },
    [refreshJobs]
  );

  const hydrateJobState = useCallback(
    (loaded: Job) => {
      setJob(loaded);
      prevStatusRef.current = loaded.status;
      setSelectedVarId(
        loaded.variables.length > 0 ? loaded.variables[0].id : null
      );
      if (loaded.transcript.length > 0) {
        setAudioSettings({
          ...DEFAULT_AUDIO_SETTINGS,
          segments: loaded.transcript,
          edited_script: loaded.transcript.map((s) => s.text).join(" "),
        });
      } else {
        setAudioSettings(DEFAULT_AUDIO_SETTINGS);
      }
      setActiveTab(
        loaded.status === "done" && loaded.output_url ? "compare" : "edit"
      );
      setCompareSplit(50);
      if (loaded.status === "discovering" || loaded.status === "rendering") {
        watchJobStatus(loaded.id);
      } else if (unsubRef.current) {
        unsubRef.current();
        unsubRef.current = null;
      }
    },
    [watchJobStatus]
  );

  // Initial mount: check health & only fetch jobs/restore last job once worker is reachable
  useEffect(() => {
    const timersRef = patchTimers.current;
    let cancelled = false;
    void refreshHealth().then((online) => {
      if (cancelled || !online) return;
      void refreshJobs();
      const savedId =
        typeof window !== "undefined" ? localStorage.getItem(LAST_JOB_KEY) : null;
      if (!savedId) return;
      void api
        .getJob(savedId)
        .then((loaded) => {
          if (!cancelled) hydrateJobState(loaded);
        })
        .catch(() => {
          if (typeof window !== "undefined") {
            localStorage.removeItem(LAST_JOB_KEY);
          }
        });
    });
    const healthInterval = setInterval(() => void refreshHealth(), 12000);

    return () => {
      cancelled = true;
      clearInterval(healthInterval);
      if (unsubRef.current) unsubRef.current();
      Object.values(timersRef).forEach(clearTimeout);
    };
  }, [hydrateJobState, refreshHealth, refreshJobs]);

  const updateProviderConfig = useCallback(
    async (patch: Partial<ProviderConfig>) => {
      try {
        const nextCfg = await api.updateConfig(patch);
        setHealth((prev) => (prev ? { ...prev, config: nextCfg } : prev));
        setErrorBanner(null);
      } catch (e) {
        setErrorBanner(
          e instanceof Error ? e.message : "Failed updating provider configuration"
        );
      }
    },
    []
  );

  const setProviderMode = useCallback(
    async (mode: RuntimeMode) => {
      await updateProviderConfig({ mode });
    },
    [updateProviderConfig]
  );

  const toggleDryRun = useCallback(
    async (dry_run: boolean) => {
      await updateProviderConfig({ dry_run });
    },
    [updateProviderConfig]
  );

  const handleSelectJob = useCallback(
    async (jobId: string) => {
      setErrorBanner(null);
      clearPendingPatches();
      try {
        const loaded = await api.getJob(jobId);
        if (typeof window !== "undefined") {
          localStorage.setItem(LAST_JOB_KEY, loaded.id);
        }
        hydrateJobState(loaded);
      } catch (e) {
        setErrorBanner(
          e instanceof Error ? e.message : "Failed loading selected project"
        );
      }
    },
    [clearPendingPatches, hydrateJobState]
  );

  const handleUpload = useCallback(
    async (file: File) => {
      clearPendingPatches();
      setUploading(true);
      setErrorBanner(null);
      try {
        const created = await api.uploadVideo(file);
        if (typeof window !== "undefined") {
          localStorage.setItem(LAST_JOB_KEY, created.id);
        }
        setJob(created);
        setSelectedVarId(null);
        setActiveTab("edit");
        setCompareSplit(50);
        setAudioSettings(DEFAULT_AUDIO_SETTINGS);
        prevStatusRef.current = "discovering";
        const disc = await api.discoverVariables(created.id);
        setJob(disc);
        watchJobStatus(created.id);
        void refreshJobs();
      } catch (e) {
        setErrorBanner(e instanceof Error ? e.message : "Upload failed");
      } finally {
        setUploading(false);
      }
    },
    [clearPendingPatches, refreshJobs, watchJobStatus]
  );

  const handleLoadSample = useCallback(async () => {
    clearPendingPatches();
    setUploading(true);
    setErrorBanner(null);
    try {
      const created = await api.createSampleJob();
      if (typeof window !== "undefined") {
        localStorage.setItem(LAST_JOB_KEY, created.id);
      }
      setJob(created);
      setSelectedVarId(null);
      setActiveTab("edit");
      setCompareSplit(50);
      setAudioSettings(DEFAULT_AUDIO_SETTINGS);
      prevStatusRef.current = "discovering";
      const disc = await api.discoverVariables(created.id);
      setJob(disc);
      watchJobStatus(created.id);
      void refreshJobs();
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : "Failed loading demo clip");
    } finally {
      setUploading(false);
    }
  }, [clearPendingPatches, refreshJobs, watchJobStatus]);

  const handleRediscover = useCallback(async () => {
    if (!job) return;
    clearPendingPatches();
    setErrorBanner(null);
    try {
      prevStatusRef.current = "discovering";
      const disc = await api.discoverVariables(job.id);
      setJob(disc);
      watchJobStatus(job.id);
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : "Discovery failed");
    }
  }, [clearPendingPatches, job, watchJobStatus]);

  const handleAddPointVariable = useCallback(
    async (sec: number, x: number, y: number, label?: string, category?: Category) => {
      if (!job) return;
      setAddingPoint(true);
      setErrorBanner(null);
      try {
        const added = await api.addPointVariable(job.id, {
          sec,
          x,
          y,
          label,
          category,
        });
        setJob((prev) =>
          prev ? { ...prev, variables: [...prev.variables, added] } : prev
        );
        setSelectedVarId(added.id);
      } catch (e) {
        setErrorBanner(
          e instanceof Error ? e.message : "Failed tracking point variable"
        );
      } finally {
        setAddingPoint(false);
      }
    },
    [job]
  );

  const handleUpdateVariable = useCallback(
    (varId: string, patch: PendingVariablePatch) => {
      if (!job) return;
      const jobId = job.id;

      // Optimistic local state
      setJob((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          variables: prev.variables.map((v) =>
            v.id !== varId
              ? v
              : {
                  ...v,
                  label: patch.label !== undefined ? patch.label : v.label,
                  category:
                    patch.category !== undefined ? patch.category : v.category,
                  edit: patch.edit ? { ...v.edit, ...patch.edit } : v.edit,
                }
          ),
        };
      });

      // Merge into pending patches so rapid edits across different fields never overwrite each other
      const existing = pendingPatches.current[varId];
      const merged: PendingVariablePatch = {
        ...existing,
        ...(patch.label !== undefined ? { label: patch.label } : {}),
        ...(patch.category !== undefined ? { category: patch.category } : {}),
        ...(patch.edit || existing?.edit
          ? { edit: { ...existing?.edit, ...patch.edit } }
          : {}),
      };
      pendingPatches.current[varId] = merged;

      if (patchTimers.current[varId]) {
        clearTimeout(patchTimers.current[varId]);
      }
      patchTimers.current[varId] = setTimeout(() => {
        const toSend = pendingPatches.current[varId];
        delete pendingPatches.current[varId];
        delete patchTimers.current[varId];
        if (!toSend) return;
        void api.patchVariable(jobId, varId, toSend).catch((e) => {
          setErrorBanner(e instanceof Error ? e.message : "Failed saving variable");
        });
      }, 400);
    },
    [job]
  );

  const handleDeleteVariable = useCallback(
    async (varId: string) => {
      if (!job) return;
      if (patchTimers.current[varId]) {
        clearTimeout(patchTimers.current[varId]);
        delete patchTimers.current[varId];
      }
      delete pendingPatches.current[varId];
      try {
        await api.deleteVariable(job.id, varId);
        setJob((prev) => {
          if (!prev) return prev;
          const remaining = prev.variables.filter((v) => v.id !== varId);
          return { ...prev, variables: remaining };
        });
        setSelectedVarId((prev) => (prev === varId ? null : prev));
      } catch (e) {
        setErrorBanner(e instanceof Error ? e.message : "Failed deleting variable");
      }
    },
    [job]
  );

  const handleUploadReference = useCallback(
    async (varId: string, file: File) => {
      if (!job) return;
      try {
        const updatedVar = await api.uploadReferenceImage(job.id, varId, file);
        setJob((prev) =>
          prev
            ? {
                ...prev,
                variables: prev.variables.map((v) =>
                  v.id === varId ? updatedVar : v
                ),
              }
            : prev
        );
      } catch (e) {
        setErrorBanner(
          e instanceof Error ? e.message : "Reference upload failed"
        );
      }
    },
    [job]
  );

  const handleTranscribe = useCallback(async () => {
    if (!job) return;
    setTranscribing(true);
    setErrorBanner(null);
    try {
      const res = await api.transcribeAudio(job.id);
      const combined = res.segments.map((s) => s.text).join(" ");
      setJob((prev) => (prev ? { ...prev, transcript: res.segments } : prev));
      setAudioSettings((prev) => ({
        ...prev,
        mode: "modify",
        segments: res.segments,
        edited_script: combined,
      }));
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : "Transcription failed");
    } finally {
      setTranscribing(false);
    }
  }, [job]);

  const handleUploadAudioLayer = useCallback(
    async (file: File) => {
      if (!job) return;
      try {
        const res = await api.uploadAudioLayer(job.id, file);
        setAudioSettings((prev) => ({
          ...prev,
          mode: "modify",
          music_layer_url: res.url,
        }));
      } catch (e) {
        setErrorBanner(e instanceof Error ? e.message : "Audio upload failed");
      }
    },
    [job]
  );

  const handleRender = useCallback(async () => {
    if (!job) return;
    setErrorBanner(null);
    const effectiveSeed = videoSettings.seed_locked
      ? videoSettings.seed
      : Math.floor(100000 + Math.random() * 899999);

    if (!videoSettings.seed_locked) {
      setVideoSettings((prev) => ({ ...prev, seed: effectiveSeed }));
    }

    try {
      await flushPendingPatches(job.id);
      prevStatusRef.current = "rendering";
      const started = await api.startRender(job.id, {
        video: { ...videoSettings, seed: effectiveSeed },
        audio: audioSettings,
      });
      setJob(started);
      watchJobStatus(job.id);
    } catch (e) {
      setErrorBanner(
        e instanceof Error ? e.message : "Render failed to start"
      );
    }
  }, [audioSettings, flushPendingPatches, job, videoSettings, watchJobStatus]);

  const handleNewProject = useCallback(() => {
    if (unsubRef.current) {
      unsubRef.current();
      unsubRef.current = null;
    }
    clearPendingPatches();
    if (typeof window !== "undefined") {
      localStorage.removeItem(LAST_JOB_KEY);
    }
    prevStatusRef.current = null;
    setJob(null);
    setSelectedVarId(null);
    setActiveTab("edit");
    setCompareSplit(50);
    setErrorBanner(null);
    setVideoSettings(DEFAULT_VIDEO_SETTINGS);
    setAudioSettings(DEFAULT_AUDIO_SETTINGS);
  }, [clearPendingPatches]);

  return {
    health,
    workerOnline,
    job,
    recentJobs,
    selectedVarId,
    setSelectedVarId,
    activeTab,
    setActiveTab,
    compareSplit,
    setCompareSplit,
    uploading,
    addingPoint,
    transcribing,
    errorBanner,
    setErrorBanner,
    videoSettings,
    setVideoSettings,
    audioSettings,
    setAudioSettings,
    updateProviderConfig,
    setProviderMode,
    toggleDryRun,
    handleSelectJob,
    handleUpload,
    handleLoadSample,
    handleRediscover,
    handleAddPointVariable,
    handleUpdateVariable,
    handleDeleteVariable,
    handleUploadReference,
    handleTranscribe,
    handleUploadAudioLayer,
    handleRender,
    handleNewProject,
  };
}
