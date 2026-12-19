// @vitest-environment jsdom
/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * "Who sent what, and when" under the command box, read from the audit log.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react';
import { DeviceCommandPanel } from './DeviceCommandPanel';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@/services/api/tesaApi', () => ({ tesaApi: { get, post } }));
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => ({ user: { permissions: { devices_manage: true } } }) }));

// one audit record as the API returns it: the time is UTC and says no zone
const record = (id: string, status: string, time: string, command: string, device = 'dc-bms', email = 'admin@localhost') => ({
  _id: `${id}-${status}`,
  timestamp: time,
  status,
  user: { email },
  resource: { type: 'device', id: device },
  details: { command_id: id, command },
  metadata: { ip_address: '203.0.113.9' },
});
const logs = (...audit_logs: unknown[]) => ({ data: { audit_logs } });

const open = () => render(<DeviceCommandPanel deviceId="dc-bms" />);
const rows = (view: ReturnType<typeof open>) => view.queryAllByRole('listitem').map((li) => li.textContent ?? '');

describe('recent commands of a device', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubEnv('TZ', 'Asia/Bangkok');
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
  });

  it('asks only for this device, and only for the rows five commands can take', async () => {
    get.mockResolvedValue(logs());
    const view = open();
    await view.findByText('No commands for this device yet.');
    expect(get).toHaveBeenCalledWith('/logs/audit?action=device.command&resource_type=device&resource_id=dc-bms&limit=10');
  });

  it('shows one row per command with who, when, what and the result', async () => {
    get.mockResolvedValue(
      logs(
        record('a', 'success', '2026-12-19T12:28:57.100000', '{"crah":26}'),
        record('a', 'requested', '2026-12-19T12:28:56.974000', '{"crah":26}'),
        record('z', 'requested', '2026-12-19T12:00:00', '{"other":1}', 'dc-power'),
      ),
    );
    const view = open();
    await view.findByText('{"crah":26}');
    expect(rows(view)).toHaveLength(1);
    expect(rows(view)[0]).toContain('admin@localhost');
    expect(rows(view)[0]).toContain('19 Dec 2026 19:28:56'); // 12:28:56 UTC, read in Bangkok
    expect(rows(view)[0]).toContain('Sent');
    expect(view.container.textContent).not.toContain('203.0.113.9'); // the sender's address is not shown
    expect(view.queryByText('{"other":1}')).toBeNull();
  });

  it('names each result, and says when it is not known', async () => {
    get.mockResolvedValue(
      logs(
        record('n', 'failure', '2026-12-19T12:03:00', '{"n":1}'),
        record('u', 'unconfirmed', '2026-12-19T12:02:00', '{"u":1}'),
        record('n', 'requested', '2026-12-19T12:03:00', '{"n":1}'),
        record('u', 'requested', '2026-12-19T12:02:00', '{"u":1}'),
        record('r', 'requested', '2026-12-19T12:01:00', '{"r":1}'),
      ),
    );
    const view = open();
    await view.findByText('{"n":1}');
    expect(rows(view)[0]).toContain('Not sent');
    expect(rows(view)[1]).toContain('Unconfirmed');
    expect(rows(view)[2]).toContain('Result unknown');
  });

  it('keeps the newest five', async () => {
    get.mockResolvedValue(
      logs(...[1, 2, 3, 4, 5, 6, 7].map((i) => record(`c${i}`, 'success', `2026-12-19T12:0${i}:00`, `{"i":${i}}`))),
    );
    const view = open();
    await view.findByText('{"i":7}');
    expect(rows(view)).toHaveLength(5);
    expect(rows(view)[0]).toContain('{"i":7}');
    expect(view.queryByText('{"i":2}')).toBeNull();
  });

  it('reads the log again after a command is sent', async () => {
    get.mockResolvedValueOnce(logs()).mockResolvedValue(logs(record('a', 'success', '2026-12-19T12:00:00', '{"led":1}')));
    post.mockResolvedValue({ success: true });
    const view = open();
    await view.findByText('No commands for this device yet.');
    fireEvent.change(view.getByLabelText('Command (JSON)'), { target: { value: '{"led":1}' } });
    fireEvent.click(view.getByRole('button', { name: 'Send command' }));
    await waitFor(() => expect(rows(view)).toHaveLength(1));
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('says so when the log cannot be read, and sending still works', async () => {
    get.mockRejectedValue(new Error('HTTP 500'));
    const view = open();
    await view.findByText('Recent commands could not be loaded.');
    fireEvent.change(view.getByLabelText('Command (JSON)'), { target: { value: '{"led":1}' } });
    expect((view.getByRole('button', { name: 'Send command' }) as HTMLButtonElement).disabled).toBe(false);
  });
});
