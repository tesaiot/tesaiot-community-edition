// @vitest-environment jsdom
/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * The command box on a device: who sees it, what it sends, and that it never
 * says "not sent" about a command that may have reached the device.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react';
import { DeviceCommandPanel } from './DeviceCommandPanel';

const { post, auth } = vi.hoisted(() => ({
  post: vi.fn(),
  auth: { user: undefined as undefined | { permissions?: Record<string, boolean> } },
}));
vi.mock('@/services/api/tesaApi', () => ({ tesaApi: { post, get: () => Promise.resolve({ data: { audit_logs: [] } }) } }));
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => auth }));

// what axios rejects with
const answer = (status: number, data?: unknown) => Object.assign(new Error(`HTTP ${status}`), { response: { status, data } });

function open() {
  const view = render(<DeviceCommandPanel deviceId="dc-bms" />);
  const box = view.getByLabelText('Command (JSON)') as HTMLTextAreaElement;
  const button = () => view.getByRole('button', { name: /send command|sending/i }) as HTMLButtonElement;
  const type = (text: string) => fireEvent.change(box, { target: { value: text } });
  return { view, type, button };
}

async function sendAndRead(text = '{"crah":26}') {
  const { view, type, button } = open();
  type(text);
  fireEvent.click(button());
  const result = await view.findByRole('status');
  return { view, result, button };
}

describe('DeviceCommandPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    auth.user = { permissions: { devices_manage: true } };
  });
  afterEach(cleanup);

  it('is not there for a user who may not update devices', () => {
    for (const user of [undefined, {}, { permissions: { devices_view: true } }]) {
      auth.user = user;
      const view = render(<DeviceCommandPanel deviceId="dc-bms" />);
      expect(view.container.innerHTML).toBe('');
      view.unmount();
    }
  });

  it('sends the text as typed, so a long number is not rounded', async () => {
    post.mockResolvedValueOnce({ success: true, status: 'sent' });
    await sendAndRead('{"id": 12345678901234567890}');
    expect(post).toHaveBeenCalledWith('/devices/dc-bms/commands/config', '{"id": 12345678901234567890}');
  });

  it('only lets a JSON object of at most 255 bytes be sent', () => {
    const { view, type, button } = open();
    expect(button().disabled).toBe(true);
    for (const text of ['led on', '[1]', '7', 'null']) {
      type(text);
      expect(button().disabled).toBe(true);
      view.getByText('Enter a JSON object, such as {"led": 1}');
    }
    // {"k":"..."} is 8 bytes around the value; a Thai letter is 3 bytes
    type(JSON.stringify({ k: 'x'.repeat(247) }));
    expect(button().disabled).toBe(false);
    view.getByText('255 / 255 bytes');
    type(JSON.stringify({ k: 'ก'.repeat(83) }));
    expect(button().disabled).toBe(true);
    view.getByText('257 / 255 bytes: too long');
    expect(post).not.toHaveBeenCalled();
  });

  it('says Sent, and not that the device has done it', async () => {
    post.mockResolvedValueOnce({ success: true, status: 'sent' });
    const { result } = await sendAndRead();
    expect(result.textContent).toMatch(/^Sent/);
    expect(result.textContent).toContain('does not mean the device has done it');
  });

  it.each([
    ['the broker could not be reached', answer(502, { code: 'COMMAND_NOT_SENT', error: 'The command was not sent: the MQTT broker could not be reached' })],
    ['the audit log could not be written', answer(503, { code: 'AUDIT_UNAVAILABLE', error: 'The command was not sent: it could not be written to the audit log' })],
    ['the server refused the command', answer(403, { error: 'Insufficient permissions' })],
  ])('says Not sent, with the reason, when %s', async (_, failure) => {
    post.mockRejectedValueOnce(failure);
    const { result } = await sendAndRead();
    expect(result.textContent).toMatch(/^Not sent/);
    expect(result.textContent).toContain((failure.response.data as { error: string }).error);
  });

  it.each([
    ['the broker did not acknowledge', answer(504, { code: 'COMMAND_UNCONFIRMED', error: 'no acknowledgement' })],
    ['a proxy gave up', answer(504, '<html>504 Gateway Time-out</html>')],
    ['a proxy answered for the server', answer(502, '<html>502 Bad Gateway</html>')],
    ['the server failed part way', answer(500, { error: 'Internal server error' })],
    ['no answer came at all', new Error('timeout of 15000ms exceeded')],
  ])('says Unconfirmed, and to look before sending again, when %s', async (_, failure) => {
    post.mockRejectedValueOnce(failure);
    const { view, result } = await sendAndRead();
    expect(result.textContent).toMatch(/^Unconfirmed/);
    expect(result.textContent).toContain('Check its telemetry before sending it again');
    expect(view.queryByRole('button', { name: /retry|again|resend/i })).toBeNull();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('cannot be pressed twice while it is sending', async () => {
    let finish: (value: unknown) => void = () => {};
    post.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)));
    const { view, type, button } = open();
    type('{"led":1}');
    fireEvent.click(button());
    expect(button().disabled).toBe(true);
    fireEvent.click(button());
    finish({ success: true });
    await view.findByRole('status');
    await waitFor(() => expect(button().disabled).toBe(false));
    expect(post).toHaveBeenCalledTimes(1);
  });
});
