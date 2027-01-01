"use client";

import { AlertTriangle, Columns2, Film, X } from "lucide-react";
import { AudioStudio } from "../components/AudioStudio";
import { BeforeAfterPlayer } from "../components/BeforeAfterPlayer";
import { Header } from "../components/Header";
import { RenderPanel } from "../components/RenderPanel";
import { UploadZone } from "../components/UploadZone";
import { VariablesPanel } from "../components/VariablesPanel";
import { VideoSettingsPanel } from "../components/VideoSettingsPanel";
import { VideoStage } from "../components/VideoStage";
import { useStudio } from "../lib/useStudio";

export default function HomePage() {
  const studio = useStudio();
  const { job } = studio;
  const hasOutput = Boolean(job?.status === "done" && job.output_url);

  return (
    <div className="min-h-screen bg-studio-bg text-studio-text">
      <Header
        health={studio.health}
        workerOnline={studio.workerOnline}
        hasJob={Boolean(job)}
        recentJobs={studio.recentJobs}
        currentJobId={job?.id ?? null}
        onModeChange={studio.setProviderMode}
        onDryRunToggle={studio.toggleDryRun}
        onUpdateProviderConfig={studio.updateProviderConfig}
        onSelectJob={studio.handleSelectJob}
        onNewProject={studio.handleNewProject}
      />

      <main className="mx-auto max-w-[1600px] px-4 py-5 sm:px-6">
        {!studio.workerOnline && (
          <div className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
            <div className="flex items-center gap-2.5">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
              <span>
                FastAPI worker is offline on port <code className="font-mono">8000</code>. Start both services with{" "}
                <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono text-amber-300">
                  npm run dev
                </code>
                .
              </span>
            </div>
          </div>
        )}

        {studio.errorBanner && (
          <div className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-xs text-red-200">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-red-400" />
              <span>{studio.errorBanner}</span>
            </div>
            <button
              type="button"
              onClick={() => studio.setErrorBanner(null)}
              className="rounded p-1 hover:bg-white/10"
              aria-label="Dismiss error"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {!job ? (
          <UploadZone
            uploading={studio.uploading}
            workerOnline={studio.workerOnline}
            onUpload={studio.handleUpload}
            onLoadSample={studio.handleLoadSample}
          />
        ) : (
          <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1.25fr)_minmax(390px,0.95fr)]">
            {/* LEFT PANEL: Video Stage / Before-After Compare */}
            <div className="space-y-3 lg:sticky lg:top-20">
              {hasOutput && (
                <div className="flex items-center justify-between gap-2 rounded-xl border border-studio-border bg-studio-panel p-1.5">
                  <div className="flex gap-1">
                    <button
                      id="tab-edit-stage"
                      type="button"
                      onClick={() => studio.setActiveTab("edit")}
                      className={`inline-flex min-h-[36px] items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                        studio.activeTab === "edit"
                          ? "bg-studio-elevated text-studio-text shadow-sm ring-1 ring-white/10"
                          : "text-studio-muted hover:text-studio-text"
                      }`}
                    >
                      <Film className="h-3.5 w-3.5 shrink-0 text-accent" />
                      <span>Edit &amp; Masks</span>
                    </button>
                    <button
                      id="tab-compare-stage"
                      type="button"
                      onClick={() => studio.setActiveTab("compare")}
                      className={`inline-flex min-h-[36px] items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                        studio.activeTab === "compare"
                          ? "bg-studio-elevated text-studio-text shadow-sm ring-1 ring-white/10"
                          : "text-studio-muted hover:text-studio-text"
                      }`}
                    >
                      <Columns2 className="h-3.5 w-3.5 shrink-0 text-accent" />
                      <span className="sm:hidden">Compare</span>
                      <span className="hidden sm:inline">Before / After Compare</span>
                    </button>
                  </div>
                  <span className="hidden pr-2 font-mono text-[11px] whitespace-nowrap text-emerald-400 sm:inline">
                    final.mp4 ready
                  </span>
                </div>
              )}

              {hasOutput && studio.activeTab === "compare" ? (
                <BeforeAfterPlayer
                  job={job}
                  splitPct={studio.compareSplit}
                  onSplitChange={studio.setCompareSplit}
                />
              ) : (
                <VideoStage
                  job={job}
                  selectedVarId={studio.selectedVarId}
                  addingPoint={studio.addingPoint}
                  onSelectVar={studio.setSelectedVarId}
                  onAddPointVariable={studio.handleAddPointVariable}
                />
              )}
            </div>

            {/* RIGHT PANEL: Render Queue, Variables, Video Settings, Audio Studio */}
            <div className="space-y-4">
              <RenderPanel
                job={job}
                health={studio.health}
                onRender={studio.handleRender}
              />

              <VariablesPanel
                variables={job.variables}
                selectedVarId={studio.selectedVarId}
                discovering={job.status === "discovering"}
                onSelect={studio.setSelectedVarId}
                onRediscover={studio.handleRediscover}
                onUpdate={studio.handleUpdateVariable}
                onDelete={studio.handleDeleteVariable}
                onUploadReference={studio.handleUploadReference}
              />

              <VideoSettingsPanel
                settings={studio.videoSettings}
                onChange={studio.setVideoSettings}
              />

              <AudioStudio
                hasSourceAudio={job.video.has_audio}
                settings={studio.audioSettings}
                transcribing={studio.transcribing}
                onChange={studio.setAudioSettings}
                onTranscribe={studio.handleTranscribe}
                onUploadMusicLayer={studio.handleUploadAudioLayer}
              />
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
