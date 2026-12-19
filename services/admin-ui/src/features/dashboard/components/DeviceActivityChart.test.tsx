// @vitest-environment jsdom
import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { DeviceActivityChart } from './DeviceActivityChart';

vi.mock('@/hooks/useAuth', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('@/services/api/tesaApi', () => ({
  tesaApi: {
    get: async (url: string) =>
      url === '/dashboard/stats'
        ? { data: { data: { devices: { total_devices: 5, active_devices: 4 }, telemetry: { message_rate_per_hour: 300 } } } }
        : { data: { success: true, available: false, data: {} } },
  },
}));

describe('DeviceActivityChart', () => {
  it('says there is no data instead of drawing figures of its own', async () => {
    render(<DeviceActivityChart />);
    await waitFor(() => expect(screen.getByText('No activity data available')).toBeTruthy());
  });
});
