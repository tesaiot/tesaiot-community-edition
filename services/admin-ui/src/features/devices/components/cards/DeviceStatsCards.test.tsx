// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DeviceStatsCards } from './DeviceStatsCards';
import { Device } from '../../types/device.types';

// the API reports a lifecycle status ("active"), never "online"
const device = (status: string, seenSecondsAgo: number | null) =>
  ({
    status,
    lastSeen: seenSecondsAgo === null ? null : new Date(Date.now() - seenSecondsAgo * 1000),
    telemetry: { messagesPerMinute: 0 },
  }) as unknown as Device;

const figure = (title: string) =>
  screen.getByText(title, { exact: true }).closest('div')!.parentElement!.querySelector('.text-2xl')!.textContent;

describe('DeviceStatsCards', () => {
  it('counts an active device that sent data just now as online', () => {
    render(<DeviceStatsCards devices={[device('active', 10), device('active', 3600), device('active', null), device('error', 10)]} />);
    expect(figure('Online')).toBe('1');
    expect(figure('Offline')).toBe('2');
    expect(figure('Errors')).toBe('1');
  });

  it('shows no message rate that nothing measured', () => {
    const unmeasured = { status: 'active', lastSeen: new Date(), telemetry: {} } as unknown as Device;
    render(<DeviceStatsCards devices={[unmeasured]} />);
    expect(screen.getAllByText('Not measured per device').length).toBeGreaterThan(0);
  });
});
