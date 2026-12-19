/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 */

import { Device } from './device.types';

// The API keeps a lifecycle status ("active"), not a live connection state, so a
// device counts as online when it was seen recently.
export const ONLINE_WINDOW_MS = 5 * 60 * 1000;

export function connectivity(device: Device, now: number = Date.now()): string {
  const status: string = device.status;
  if (status !== 'active' && status !== 'offline') return status;
  const seen = device.lastSeen ? device.lastSeen.getTime() : 0;
  return now - seen < ONLINE_WINDOW_MS ? 'online' : 'offline';
}

/** How many devices of an API list (which names the time last_seen) are online. */
export function countOnline(rows: any[], now: number = Date.now()): number {
  return rows.filter((row) => {
    const seen = row.last_seen || row.lastSeen;
    return connectivity({ ...row, lastSeen: seen ? new Date(seen) : null }, now) === 'online';
  }).length;
}
