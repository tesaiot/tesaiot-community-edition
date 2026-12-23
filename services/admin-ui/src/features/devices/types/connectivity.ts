/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 */

import { Device } from './device.types';

// `status` is the record's lifecycle ("active"). `connectionStatus` is the device's
// session on the broker; for an HTTPS device, whether it reported lately.
type Linked = { connectionStatus?: string; connection_status?: string };

export function isOnline(device: Linked): boolean {
  const link = device.connectionStatus || device.connection_status;
  // "online" is the word some devices report about themselves
  return link === 'connected' || link === 'online';
}

// What a table or a filter says: a lifecycle state that matters stays; an ordinary
// device reads online or offline by its link.
export function connectivity(device: Device | (Linked & { status?: string })): string {
  const status = device.status || '';
  if (status && !['active', 'online', 'offline'].includes(status)) return status;
  return isOnline(device as Linked) ? 'online' : 'offline';
}

/** How many devices of an API list are online. */
export function countOnline(rows: any[]): number {
  return rows.filter((row) => connectivity(row) === 'online').length;
}
