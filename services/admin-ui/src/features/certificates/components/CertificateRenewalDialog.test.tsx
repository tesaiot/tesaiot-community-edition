// @vitest-environment jsdom
import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CertificateRenewalDialog } from './CertificateRenewalDialog';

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

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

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
});
