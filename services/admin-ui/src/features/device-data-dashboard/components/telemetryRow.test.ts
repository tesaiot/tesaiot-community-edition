import { describe, expect, it } from 'vitest';
import { seedRow } from './telemetryRow';

const device = { id: 'pump-1', name: 'Pump', status: 'online' };

describe('seedRow', () => {
  it('shows nothing for a battery or signal the device never sent', () => {
    const row = seedRow({ timestamp: '2026-12-20T00:00:00Z', temperature: 25 }, device);
    expect(row.batteryLevel).toBeUndefined();
    expect(row.signalStrength).toBeUndefined();
    expect(row.temperature).toBe(25);
  });

  it('shows what the device sent', () => {
    const row = seedRow({ timestamp: '2026-12-20T00:00:00Z', battery: 0, rssi: -61 }, device);
    expect(row.batteryLevel).toBe(0);
    expect(row.signalStrength).toBe(-61);
  });
});
