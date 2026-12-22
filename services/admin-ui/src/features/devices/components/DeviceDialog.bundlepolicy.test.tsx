// @vitest-environment jsdom
/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * After Add Device, the two "Include" switches agree with the certificate policy
 * shown under them.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { DeviceDialog } from './DeviceDialog';

let allowed = false;

const authFetch = vi.fn(async (url: string) => {
  if (url === '/api/v1/devices/') {
    return new Response(JSON.stringify({ device_id: 'dev-7', mqtt_password: 'example-only' }));
  }
  if (url === '/api/v1/certificates/policies/certificates') {
    const policy = { allow_bundle_include_password: allowed, allow_bundle_include_api_key: allowed };
    return new Response(JSON.stringify({ policy }));
  }
  return new Response('{}', { status: 404 });
});
const download = vi.hoisted(() => vi.fn());

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() } }));
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => ({ user: { role: 'org_admin' } }) }));
vi.mock('@/utils/auth-fetch', () => ({
  default: (url: string) => authFetch(url),
  authFetch: (url: string) => authFetch(url),
}));
vi.mock('@/services/api/tesaApi', () => ({ tesaApi: { downloadServerTlsBundle: download } }));

globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

async function createServerTlsDevice() {
  Element.prototype.scrollIntoView = vi.fn();
  render(<DeviceDialog open onOpenChange={vi.fn()} mode="create" />);
  fireEvent.change(document.querySelector('#device-name')!, { target: { value: 'Pump 7' } });
  for (const next of [/^next/i, /^next: data schema/i]) {
    fireEvent.click(screen.getByRole('button', { name: next }));
  }
  fireEvent.click(screen.getByRole('button', { name: 'Create Device' }));
  await screen.findByText('Download Server‑TLS Bundles', {}, { timeout: 8000 });
}

const toggle = (id: string) => document.querySelector<HTMLButtonElement>(`#${id}`)!;

describe('DeviceDialog, bundle switches', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it.each([
    [false, 'false', true],
    [true, 'true', false],
  ])('policy allows: %s', async (allow, checked, disabled) => {
    allowed = allow;
    await createServerTlsDevice();
    for (const id of ['inc-pass', 'inc-api']) {
      await waitFor(() => expect(toggle(id).getAttribute('aria-checked')).toBe(checked));
      expect(toggle(id).disabled).toBe(disabled);
    }
    fireEvent.click(screen.getByRole('button', { name: /mqtts server.tls bundle/i }));
    await waitFor(() => expect(download).toHaveBeenCalledWith(
      'dev-7', { include_password: allow, include_api_key: allow, flavor: 'mqtt' },
    ));
  }, 20000);
});
