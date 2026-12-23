// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DeviceStatsCards } from './DeviceStatsCards';
import { Device } from '../../types/device.types';

// the API reports a lifecycle status ("active") and, beside it, the connection
const device = (status: string, connectionStatus?: string) =>
  ({
    status,
    connectionStatus,
    lastSeen: new Date(),
    telemetry: { messagesPerMinute: 0 },
  }) as unknown as Device;

const figure = (title: string) =>
  screen.getByText(title, { exact: true }).closest('div')!.parentElement!.querySelector('.text-2xl')!.textContent;

describe('DeviceStatsCards', () => {
  it('counts the connected devices as online and all the others as offline', () => {
    render(<DeviceStatsCards devices={[device('active', 'connected'), device('active', 'disconnected'), device('active'), device('error', 'connected')]} />);
    expect(figure('Online')).toBe('1');
    expect(figure('Offline')).toBe('3');
    expect(figure('Errors')).toBe('1');
  });

  it('shows no message rate card, since none is measured per device', () => {
    render(<DeviceStatsCards devices={[device('active', 'connected')]} />);
    expect(screen.queryByText('Messages/min')).toBeNull();
  });
});
