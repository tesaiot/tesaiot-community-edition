// @vitest-environment jsdom
import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CertificateRenewalDialog } from './CertificateRenewalDialog';

const download = vi.hoisted(() => vi.fn());
const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock('../utils/certificateOperations', () => ({ downloadCertificateBundle: download }));
vi.mock('sonner', () => ({ toast: toasts }));

const certificate = {
  id: 'c1', deviceId: 'pump-1', deviceName: 'Pump', deviceType: 'sensor', status: 'expiring' as const,
  issuedAt: '2026-01-01T00:00:00Z', expiresAt: '2027-01-01T00:00:00Z', daysUntilExpiry: 10,
  serialNumber: 'OLD1', algorithm: 'ECC-P256',
};

async function renew(answer: { ok: boolean; status: number; body: unknown }) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) =>
    url.endsWith('/certificate/renew')
      ? { ok: answer.ok, status: answer.status, json: async () => answer.body }
      : { ok: false, status: 404, json: async () => ({}) }));
  render(<CertificateRenewalDialog open onOpenChange={() => {}} certificate={certificate} />);
  fireEvent.click(screen.getByText('Continue'));
  fireEvent.click(screen.getByRole('button', { name: 'Renew Certificate' }));
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

describe('CertificateRenewalDialog', () => {
  it('does not report a renewal the server refused', async () => {
    await renew({ ok: false, status: 500, body: { error: 'Failed to renew certificate' } });
    await waitFor(() => expect(screen.getByText(/Failed to renew certificate/)).toBeTruthy(), { timeout: 8000 });
    expect(screen.queryByText('Certificate Renewed Successfully!')).toBeNull();
  }, 15000);

  it('shows the serial number the server issued', async () => {
    await renew({ ok: true, status: 200, body: { certificate: { serialNumber: '4A:0F:REAL', validTo: '2027-12-20T00:00:00Z', algorithm: 'ECC-P256' } } });
    await waitFor(() => expect(screen.getByText('4A:0F:REAL')).toBeTruthy(), { timeout: 8000 });
  }, 15000);

  const issued = { ok: true, status: 200, body: { certificate: { serialNumber: 'S1' } } };

  it('downloads the bundle of the renewed certificate, when asked and on the button', async () => {
    download.mockResolvedValue(undefined);
    await renew(issued);
    await waitFor(() => expect(download).toHaveBeenCalledWith('pump-1'), { timeout: 8000 });
    fireEvent.click(screen.getByText('Download Certificate Bundle'));
    await waitFor(() => expect(download).toHaveBeenCalledTimes(2));
  }, 15000);

  it('says so when there is no file to download', async () => {
    download.mockRejectedValue(new Error('Download failed'));
    await renew(issued);
    await waitFor(() => expect(toasts.error).toHaveBeenCalledWith('Could not download the certificate bundle'), { timeout: 8000 });
    expect(toasts.success).not.toHaveBeenCalledWith('Certificate bundle downloaded');
  }, 15000);

  it('offers no revocation it does not perform', () => {
    render(<CertificateRenewalDialog open onOpenChange={() => {}} certificate={certificate} />);
    expect(screen.queryByText('Revoke old certificate')).toBeNull();
  });
});
