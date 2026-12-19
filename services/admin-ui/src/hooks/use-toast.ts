/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Origin: TESAIoT Secure IoT Platform (relicensed subset for the Community Edition).
 */

import type { ReactNode } from 'react';
import { toast as sonner } from 'sonner';

export interface Toast {
  id: string;
  title?: string;
  description?: string;
  action?: ReactNode;
  variant?: 'default' | 'destructive' | 'warning';
  duration?: number;
}

/** `id`: give a message that can repeat a fixed one, so it is on screen once. */
type ToastOptions = Omit<Toast, 'id'> & { id?: string };
type ToastId = string | number;

/**
 * Callers pass on what a server answered (error.response.data.detail or .error),
 * which can be an object or a list. React throws on those, so make text of them.
 */
function asText(value: unknown): string | undefined {
  if (value === undefined || value === null || value === '') return undefined;
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.map(asText).filter(Boolean).join('; ');
  if (typeof value === 'object') {
    const { message, msg, error } = value as Record<string, unknown>;
    const said = message ?? msg ?? error;
    return typeof said === 'string' ? said : JSON.stringify(value);
  }
  return String(value);
}

/** Draws through sonner, the only toaster the app mounts (see App.tsx). */
function show({ title, description, action, variant, duration }: ToastOptions, id?: ToastId): ToastId {
  const draw = variant === 'destructive' ? sonner.error : variant === 'warning' ? sonner.warning : sonner;
  const heading = asText(title);
  const body = asText(description);
  return draw(heading ?? body ?? '', {
    id,
    description: heading ? body : undefined,
    action,
    duration: duration ?? 5000,
  });
}

function dismiss(id?: ToastId) {
  sonner.dismiss(id);
}

function toast(options: ToastOptions) {
  const id = show(options, options.id);
  return {
    id: String(id),
    dismiss: () => dismiss(id),
    update: (next: ToastOptions) => {
      show(next, id);
    },
  };
}

export function useToast() {
  return { toast, dismiss };
}
