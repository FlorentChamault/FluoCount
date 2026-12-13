"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { SimpleForm } from "./AccountForm";

interface SliderProps {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  display: string;
  disabled?: boolean;
  onLive?: (value: number) => void;
  onCommit?: (value: number) => void;
}

/** `onLive` pendant le glissement, `onCommit` au relâchement (un seul enregistrement). */
export function Slider({ label, value, min, max, step, display, disabled, onLive, onCommit }: SliderProps) {
  const input = useRef<HTMLInputElement>(null);
  const commit = useRef(onCommit);
  useEffect(() => {
    commit.current = onCommit;
  });
  useEffect(() => {
    const element = input.current;
    const handler = () => element && commit.current?.(Number(element.value));
    element?.addEventListener("change", handler); // React n'expose que l'évènement « input »
    return () => element?.removeEventListener("change", handler);
  }, []);
  return (
    <label className="block text-sm">
      <span className="flex justify-between gap-3">
        <span>{label}</span>
        <span className="font-medium tabular-nums" aria-hidden="true">
          {display}
        </span>
      </span>
      <input
        ref={input}
        type="range"
        aria-valuetext={display}
        className="mt-1 h-6 w-full"
        {...{ min, max, step, value, disabled }}
        onChange={(e) => onLive?.(Number(e.target.value))}
      />
    </label>
  );
}

interface NumberFieldProps {
  label: string;
  hint?: string;
  value: number | null;
  nullable?: boolean;
  step?: number;
  min?: number;
  max?: number;
  onCommit: (value: number | null) => void;
}

/** Enregistre en quittant le champ ou avec Entrée. */
export function NumberField({ label, hint, value, nullable, step = 1, min, max, onCommit }: NumberFieldProps) {
  const shown = value === null ? "" : String(value);
  const [draft, setDraft] = useState<string | null>(null);
  function commit(input: HTMLInputElement) {
    if (draft === null) return;
    setDraft(null);
    const next = draft.trim() === "" ? null : Number(draft);
    if (next === value || (next === null && !nullable) || !input.validity.valid) return;
    onCommit(next);
  }
  return (
    <label className="block text-sm">
      {label}
      <input
        type="number"
        className="field mt-1 tabular-nums"
        {...{ step, min, max }}
        value={draft ?? shown}
        placeholder={nullable ? "Non réglé" : undefined}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={(e) => commit(e.target)}
        onKeyDown={(e) => e.key === "Enter" && commit(e.currentTarget)}
      />
      {hint && <span className="mt-1 block text-soft">{hint}</span>}
    </label>
  );
}

interface FormDialogProps {
  trigger: string;
  triggerLabel?: string;
  className?: string;
  title: string;
  action: string;
  children: ReactNode;
  onSubmit: (value: (name: string) => string) => Promise<void>;
}

/** Se ferme quand `onSubmit` réussit ; sinon affiche l'erreur et garde la saisie. */
export function FormDialog({ trigger, triggerLabel, className, title, action, children, onSubmit }: FormDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (open) dialog.current?.showModal();
  }, [open]);
  return (
    <>
      <button type="button" className={className ?? "btn-quiet"} aria-label={triggerLabel} onClick={() => setOpen(true)}>
        {trigger}
      </button>
      {/* Monté à l'ouverture : les champs repartent des valeurs enregistrées. */}
      {open && (
        <dialog
          ref={dialog}
          aria-label={title}
          className="m-auto w-[min(30rem,calc(100vw-2rem))] rounded-xl bg-card p-6 text-left whitespace-normal text-ink backdrop:bg-night/50"
          onClose={() => setOpen(false)}
        >
          <h2 className="mb-4 text-lg font-semibold">{title}</h2>
          <SimpleForm
            action={action}
            onSubmit={async (value) => {
              await onSubmit(value);
              setOpen(false);
            }}
          >
            {children}
          </SimpleForm>
          <button type="button" className="btn-quiet mt-2 w-full" onClick={() => setOpen(false)}>
            Annuler
          </button>
        </dialog>
      )}
    </>
  );
}

interface ConfirmProps {
  trigger: string;
  triggerLabel?: string;
  className?: string;
  title: string;
  action: string;
  disabled?: boolean;
  children: ReactNode;
  onConfirm: () => void;
}

export function Confirm({ trigger, triggerLabel, className, title, action, disabled, children, onConfirm }: ConfirmProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        className={className ?? "btn-danger"}
        aria-label={triggerLabel}
        disabled={disabled}
        onClick={() => dialog.current?.showModal()}
      >
        {trigger}
      </button>
      <dialog
        ref={dialog}
        className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-xl bg-card p-6 text-left text-ink backdrop:bg-night/50"
      >
        <h2 className="text-lg font-semibold">{title}</h2>
        <div className="mt-2 text-sm text-soft">{children}</div>
        <div className="mt-6 flex flex-wrap justify-end gap-2">
          <button type="button" className="btn-quiet" onClick={() => dialog.current?.close()}>
            Annuler
          </button>
          <button
            type="button"
            className="btn bg-brick text-white"
            onClick={() => {
              dialog.current?.close();
              onConfirm();
            }}
          >
            {action}
          </button>
        </div>
      </dialog>
    </>
  );
}
