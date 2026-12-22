// @vitest-environment jsdom
/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Creating an mTLS device (auto-generated or from a CSR): the issue answer
 * carries details and download links, and the saved files hold the PEM text.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { DeviceDialog } from './DeviceDialog';

const pem = (label: string) => `-----BEGIN ${label}-----\nQUJD\n-----END ${label}-----\n`;
const CERT = pem('CERTIFICATE');
const CHAIN = pem('CERTIFICATE') + pem('CERTIFICATE');
const KEY = pem('EC PRIVATE KEY');

const base = '/api/v1/certificates/devices/dev-7/certificate';
let files: Record<string, { status: number; body: string }>;

const authFetch = vi.fn(async (url: string) => {
  if (url === '/api/v1/devices/') return new Response(JSON.stringify({ device_id: 'dev-7' }));
  if (url === '/api/v1/certificates/policies/certificates') {
    const policy = { allow_server_side_key_gen: true, retain_private_key_at_rest: true };
    return new Response(JSON.stringify({ policy }));
  }
  if (url === base) {
    return new Response(JSON.stringify({
      message: 'Certificate issued successfully',
      certificate: { serial_number: 'aa:bb', algorithm: 'ECC P-256' },
      download_urls: {
        device_cert: `${base}/download/device-cert`,
        device_key: `${base}/download/device-key`,
        ca_chain: `${base}/download/ca-chain`,
      },
    }));
  }
  if (url === '/api/v1/certificates/validate-csr') return new Response(JSON.stringify({ isValid: true }));
  if (url === `${base}/sign-csr`) {
    return new Response(JSON.stringify({
      message: 'Certificate signed successfully',
      certificate: { serial_number: 'cc:dd', algorithm: 'ECC P-256' },
      download_urls: {
        device_cert: `${base}/download/device-cert`,
        ca_chain: `${base}/download/ca-chain`,
      },
    }));
  }
  const file = files[url.replace(`${base}/download/`, '')];
  return file ? new Response(file.body, { status: file.status }) : new Response('{}', { status: 404 });
});

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() }));

vi.mock('sonner', () => ({ toast }));
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => ({ user: { role: 'org_admin' } }) }));
vi.mock('@/utils/auth-fetch', () => ({
  default: (url: string) => authFetch(url),
  authFetch: (url: string) => authFetch(url),
}));
vi.mock('@/services/api/tesaApi', () => ({ tesaApi: {} }));

globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

let saved: { name: string; blob: Blob }[];

const textOf = (blob: Blob) => new Promise<string>((resolve) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result));
  reader.readAsText(blob);
});
const savedFiles = async () =>
  Object.fromEntries(await Promise.all(saved.map(async (f) => [f.name, await textOf(f.blob)])));

async function createMtlsDevice(csr?: string) {
  render(<DeviceDialog open onOpenChange={vi.fn()} mode="create" />);
  fireEvent.change(document.querySelector('#device-name')!, { target: { value: 'Pump 7' } });
  fireEvent.click(screen.getByRole('button', { name: 'Authentication Mode' }));
  fireEvent.click(await screen.findByText('Mutual TLS (Certificate Authentication)'));
  for (const next of [/^next/i, /^next: data schema/i, /^next: certificate options/i]) {
    fireEvent.click(screen.getByRole('button', { name: next }));
  }
  if (csr) {
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Paste Text' }));
    fireEvent.change(screen.getByPlaceholderText(/paste your csr/i), { target: { value: csr } });
    const sign = () => screen.getByRole<HTMLButtonElement>('button', { name: /create device & sign csr/i });
    await waitFor(() => expect(sign().disabled).toBe(false), { timeout: 4000 });
    fireEvent.click(sign());
  } else {
    const auto = () => document.querySelector<HTMLButtonElement>('#cert-auto-generate')!;
    await waitFor(() => expect(auto().disabled).toBe(false));
    fireEvent.click(auto());
    fireEvent.click(screen.getByRole('button', { name: 'Create Device' }));
  }
  return screen.findByRole('button', { name: /download all/i }, { timeout: 8000 });
}

describe('DeviceDialog, files of a new certificate', () => {
  beforeEach(() => {
    saved = [];
    files = {
      'device-cert': { status: 200, body: CERT },
      'ca-chain': { status: 200, body: CHAIN },
      'device-key': { status: 200, body: KEY },
    };
    Element.prototype.scrollIntoView = vi.fn();
    const blobs = new Map<string, Blob>();
    URL.createObjectURL = (blob: Blob) => {
      const url = `blob:${blobs.size}`;
      blobs.set(url, blob);
      return url;
    };
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      saved.push({ name: this.download, blob: blobs.get(this.getAttribute('href')!)! });
    });
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.clearAllMocks();
  });

  it('saves the certificate, the key and the CA chain as PEM text', async () => {
    fireEvent.click(await createMtlsDevice());
    await waitFor(() => expect(saved).toHaveLength(3));
    expect(await savedFiles()).toEqual({
      'dev-7.crt': CERT,
      'dev-7.key': KEY,
      'dev-7-ca-chain.crt': CHAIN,
    });
    expect(screen.queryByText(/signed from your CSR/i)).toBeNull();
  }, 20000);

  it('saves no file for a part the server does not give, and says which', async () => {
    files['device-key'] = { status: 403, body: '{"error":"DOWNLOAD_FORBIDDEN","message":"Disabled by policy"}' };
    files['ca-chain'] = { status: 200, body: '' };
    fireEvent.click(await createMtlsDevice());
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(await savedFiles()).toEqual({ 'dev-7.crt': CERT });
    const said = String(toast.error.mock.calls.at(-1)![0]);
    expect(said).toMatch(/private key \(Disabled by policy\)/i);
    expect(said).toMatch(/CA chain/i);
    expect(toast.success).not.toHaveBeenCalledWith(expect.stringMatching(/certificate files downloaded/i));
  }, 20000);

  it('saves the certificate and the CA chain of a signed CSR, with no key file', async () => {
    fireEvent.click(await createMtlsDevice(pem('CERTIFICATE REQUEST')));
    await waitFor(() => expect(saved).toHaveLength(2));
    expect(await savedFiles()).toEqual({ 'dev-7.crt': CERT, 'dev-7-ca-chain.crt': CHAIN });
    expect(screen.getByText(/signed from your CSR/i)).toBeTruthy();
    expect(toast.error).not.toHaveBeenCalled();
  }, 20000);
});
