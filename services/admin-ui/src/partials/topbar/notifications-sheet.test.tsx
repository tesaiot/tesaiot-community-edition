// @vitest-environment jsdom
/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * "Archive all" and "Mark all as read" act on the list. With nothing in it they
 * must not be offered: this edition's feed is always empty and has no service
 * behind the two buttons.
 */
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { cleanup, render, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { NotificationsSheet } from './notifications-sheet';

const { getNotifications } = vi.hoisted(() => ({ getNotifications: vi.fn() }));
vi.mock('@/services/api/tesaApi', () => ({ tesaApi: { getNotifications } }));
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => ({ isAuthenticated: true }) }));

beforeAll(() => {
  // the sheet's parts ask for these and jsdom does not have them
  window.matchMedia ??= (query: string) =>
    ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }) as unknown as MediaQueryList;
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});
afterEach(cleanup);

async function openWith(notifications: unknown[]) {
  getNotifications.mockResolvedValue({ notifications });
  const view = render(
    <MemoryRouter>
      <NotificationsSheet trigger={<button>bell</button>} open />
    </MemoryRouter>,
  );
  const button = (name: string) => view.getByRole('button', { name }) as HTMLButtonElement;
  // the labels change while the list loads
  await waitFor(() => button('Archive all'));
  await waitFor(() => expect(getNotifications).toHaveBeenCalled());
  return () => [button('Archive all').disabled, button('Mark all as read').disabled];
}

describe('NotificationsSheet, the two "all" buttons', () => {
  it('are off with an empty list and on when there is something in it', async () => {
    const empty = await openWith([]);
    await waitFor(() => expect(empty()).toEqual([true, true]));
    cleanup();

    const one = await openWith([
      { id: 'n1', type: 'system', title: 'Hello', message: 'there', status: 'unread', priority: 'low', created_at: '2026-12-19T00:00:00Z' },
    ]);
    await waitFor(() => expect(one()).toEqual([false, false]));
  });
});
