'use client';

import { useEffect, useId, useState } from 'react';
import { X } from 'lucide-react';

type TypedConfirmDialogProps = {
  open: boolean;
  title: string;
  description: string;
  expected: string;
  confirmLabel?: string;
  busy?: boolean;
  /** Change this to clear the input, for example when the dialog switches from delete to force delete. */
  resetKey?: string;
  onConfirm: () => void | Promise<void>;
  onClose: () => void;
};

export function TypedConfirmDialog({
  open,
  title,
  description,
  expected,
  confirmLabel = 'Delete',
  busy = false,
  resetKey,
  onConfirm,
  onClose,
}: TypedConfirmDialogProps) {
  const [value, setValue] = useState('');
  const inputId = useId();
  const titleId = useId();

  useEffect(() => {
    if (open) setValue('');
  }, [open, expected, resetKey]);

  if (!open) return null;

  const matches = expected.length > 0 && value === expected;

  const submit = () => {
    if (!matches || busy) return;
    void Promise.resolve(onConfirm()).catch(() => {
      // Callers report their own errors.
    });
  };

  return (
    <div
      className="fixed inset-0 z-[10050] flex items-center justify-center bg-black/40 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="w-full max-w-md rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900"
        onKeyDown={(event) => {
          if (event.key === 'Escape' && !busy) onClose();
          if (event.key === 'Enter') {
            event.preventDefault();
            submit();
          }
        }}
      >
        <div className="flex items-start justify-between gap-4 border-b border-gray-100 px-5 py-4 dark:border-neutral-800">
          <h3 id={titleId} className="text-base font-semibold text-gray-900 dark:text-white">
            {title}
          </h3>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="rounded-md p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700 disabled:opacity-50 dark:hover:bg-neutral-800 dark:hover:text-neutral-200"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="space-y-4 px-5 py-4">
          <p className="text-sm leading-6 text-gray-600 dark:text-neutral-300">{description}</p>
          <div>
            <label htmlFor={inputId} className="block text-sm font-medium text-gray-700 dark:text-neutral-200">
              Type <span className="font-mono text-gray-900 dark:text-white">{expected}</span> to confirm
            </label>
            <input
              id={inputId}
              autoFocus
              value={value}
              onChange={(event) => setValue(event.target.value)}
              disabled={busy}
              autoComplete="off"
              spellCheck={false}
              className="mt-2 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 font-mono text-sm text-gray-900 outline-none ring-red-500 focus:border-red-500 focus:ring-2 disabled:opacity-60 dark:border-neutral-600 dark:bg-neutral-950 dark:text-white"
            />
          </div>
        </div>
        <div className="flex items-center justify-end gap-2 border-t border-gray-100 px-5 py-4 dark:border-neutral-800">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="rounded-lg border border-gray-200 px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={!matches || busy}
            className="rounded-lg bg-red-600 px-3 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {busy ? 'Working...' : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
