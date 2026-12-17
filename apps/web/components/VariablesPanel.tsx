"use client";

import { Boxes, RefreshCw } from "lucide-react";
import { useState } from "react";
import type { Category, Variable, VariableEdit } from "../lib/types";
import { Section } from "./ui/Controls";
import { VariableCard } from "./VariableCard";

interface VariablesPanelProps {
  variables: Variable[];
  selectedVarId: string | null;
  discovering: boolean;
  onSelect: (varId: string) => void;
  onRediscover: () => void;
  onUpdate: (
    varId: string,
    patch: { label?: string; category?: Category; edit?: Partial<VariableEdit> }
  ) => void;
  onDelete: (varId: string) => void;
  onUploadReference: (varId: string, file: File) => void;
}

export function VariablesPanel({
  variables,
  selectedVarId,
  discovering,
  onSelect,
  onRediscover,
  onUpdate,
  onDelete,
  onUploadReference,
}: VariablesPanelProps) {
  const [open, setOpen] = useState(true);
  const modifiedCount = variables.filter((v) => v.edit.action !== "keep").length;

  return (
    <Section
      id="variables-section"
      title={`Variables (${variables.length})`}
      subtitle={
        modifiedCount > 0
          ? `${modifiedCount} scheduled for edit`
          : "Select an Action Mode to modify entities"
      }
      icon={<Boxes className="h-4 w-4" />}
      open={open}
      onToggle={() => setOpen((o) => !o)}
      rightSlot={
        <button
          id="rediscover-btn"
          type="button"
          disabled={discovering}
          onClick={onRediscover}
          className="inline-flex items-center gap-1 rounded-md border border-studio-borderStrong bg-studio-elevated px-2.5 py-1 text-[11px] font-medium text-studio-muted transition hover:border-accent/60 hover:text-studio-text disabled:opacity-50"
        >
          <RefreshCw
            className={`h-3 w-3 ${discovering ? "animate-spin text-accent" : ""}`}
          />
          Re-Discover
        </button>
      }
    >
      {variables.length === 0 ? (
        <div className="studio-inset rounded-lg p-4 text-center text-xs text-studio-dim">
          {discovering
            ? "Discovering video entities and propagating SAM 2.1 masks..."
            : "No variables yet. Click Re-Discover or use Click-to-Add on the video frame."}
        </div>
      ) : (
        <div className="space-y-3">
          {variables.map((v) => (
            <VariableCard
              key={v.id}
              variable={v}
              selected={v.id === selectedVarId}
              onSelect={() => onSelect(v.id)}
              onUpdate={(patch) => onUpdate(v.id, patch)}
              onDelete={() => onDelete(v.id)}
              onUploadReference={(file) => onUploadReference(v.id, file)}
            />
          ))}
        </div>
      )}
    </Section>
  );
}
