import type {
  Category,
  Health,
  Job,
  ProviderConfig,
  RenderRequest,
  TranscriptSegment,
  Variable,
  VariableEdit,
  VisionProvider,
} from "./types";

// Defaults to the same-origin Next.js proxy (see next.config.mjs). Set
// NEXT_PUBLIC_WORKER_URL (e.g. http://localhost:8000) to call the worker directly.
export const WORKER_URL = (process.env.NEXT_PUBLIC_WORKER_URL || "/worker").replace(/\/+$/, "");

export function fileUrl(path: string | null | undefined): string {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return `${WORKER_URL}${normalized}`;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${WORKER_URL}${path}`, init);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string" && data.detail) {
        detail = data.detail;
      } else if (Array.isArray(data.detail)) {
        const msgs = data.detail
          .map((item: { loc?: unknown[]; msg?: string }) => {
            const field = Array.isArray(item.loc)
              ? item.loc.slice(1).join(".")
              : "";
            return field && item.msg ? `${field}: ${item.msg}` : item.msg || "";
          })
          .filter(Boolean);
        if (msgs.length > 0) detail = msgs.join("; ");
      }
    } catch {
      const txt = await res.text();
      if (txt) detail = txt;
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export function getHealth(): Promise<Health> {
  return apiFetch<Health>("/health");
}

export function updateConfig(patch: Partial<ProviderConfig>): Promise<ProviderConfig> {
  return apiFetch<ProviderConfig>("/config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
}

export function uploadVideo(file: File): Promise<Job> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch<Job>("/jobs/upload", {
    method: "POST",
    body: form,
  });
}

export function createSampleJob(): Promise<Job> {
  return apiFetch<Job>("/jobs/sample", { method: "POST" });
}

export function listJobs(): Promise<Job[]> {
  return apiFetch<Job[]>("/jobs");
}

export function getJob(jobId: string): Promise<Job> {
  return apiFetch<Job>(`/jobs/${encodeURIComponent(jobId)}`);
}

export function discoverVariables(
  jobId: string,
  provider?: VisionProvider
): Promise<Job> {
  return apiFetch<Job>(`/jobs/${encodeURIComponent(jobId)}/discover`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(provider ? { provider } : {}),
  });
}

export function addPointVariable(
  jobId: string,
  payload: {
    sec: number;
    x: number;
    y: number;
    label?: string;
    category?: Category;
  }
): Promise<Variable> {
  return apiFetch<Variable>(
    `/jobs/${encodeURIComponent(jobId)}/add-point-variable`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export function patchVariable(
  jobId: string,
  varId: string,
  patch: {
    label?: string;
    category?: Category;
    edit?: Partial<VariableEdit>;
  }
): Promise<Variable> {
  return apiFetch<Variable>(
    `/jobs/${encodeURIComponent(jobId)}/variables/${encodeURIComponent(varId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }
  );
}

export function deleteVariable(
  jobId: string,
  varId: string
): Promise<{ ok: boolean }> {
  return apiFetch<{ ok: boolean }>(
    `/jobs/${encodeURIComponent(jobId)}/variables/${encodeURIComponent(varId)}`,
    { method: "DELETE" }
  );
}

export function uploadReferenceImage(
  jobId: string,
  varId: string,
  file: File
): Promise<Variable> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch<Variable>(
    `/jobs/${encodeURIComponent(jobId)}/variables/${encodeURIComponent(varId)}/reference`,
    { method: "POST", body: form }
  );
}

export function transcribeAudio(
  jobId: string
): Promise<{ segments: TranscriptSegment[] }> {
  return apiFetch<{ segments: TranscriptSegment[] }>(
    `/jobs/${encodeURIComponent(jobId)}/audio/transcribe`,
    { method: "POST" }
  );
}

export function uploadAudioLayer(
  jobId: string,
  file: File
): Promise<{ url: string }> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch<{ url: string }>(
    `/jobs/${encodeURIComponent(jobId)}/audio/layer`,
    { method: "POST", body: form }
  );
}

export function startRender(jobId: string, req: RenderRequest): Promise<Job> {
  return apiFetch<Job>(`/jobs/${encodeURIComponent(jobId)}/render`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });
}

export function subscribeJobStatus(
  jobId: string,
  onUpdate: (job: Job) => void,
  onError?: (err: string) => void
): () => void {
  let closed = false;
  let es: EventSource | null = null;
  let pollTimer: ReturnType<typeof setInterval> | null = null;

  const stop = () => {
    closed = true;
    if (es) {
      es.close();
      es = null;
    }
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  };

  const startPolling = () => {
    if (closed || pollTimer) return;
    const pollOnce = async () => {
      if (closed) return;
      try {
        const job = await apiFetch<Job>(
          `/jobs/${encodeURIComponent(jobId)}/status?poll=1`
        );
        onUpdate(job);
        if (job.status === "ready" || job.status === "done" || job.status === "error") {
          stop();
        }
      } catch (e) {
        onError?.(e instanceof Error ? e.message : "Status polling error");
      }
    };
    void pollOnce();
    pollTimer = setInterval(() => void pollOnce(), 1500);
  };

  if (typeof window !== "undefined" && typeof EventSource !== "undefined") {
    es = new EventSource(`${WORKER_URL}/jobs/${encodeURIComponent(jobId)}/status`);
    es.onmessage = (ev) => {
      if (closed) return;
      try {
        const parsed = JSON.parse(ev.data) as Job;
        onUpdate(parsed);
        if (
          parsed.status === "ready" ||
          parsed.status === "done" ||
          parsed.status === "error"
        ) {
          stop();
        }
      } catch {
        // ignore malformed heartbeat
      }
    };
    es.onerror = () => {
      if (closed) return;
      es?.close();
      es = null;
      startPolling();
    };
  } else {
    startPolling();
  }

  return stop;
}
