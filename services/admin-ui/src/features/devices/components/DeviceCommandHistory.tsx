/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * The last commands sent to one device: who, when, what and the result, from
 * the audit log (action device.command).
 */

import { useEffect, useState } from 'react';
import { format } from 'date-fns';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { tesaApi } from '@/services/api/tesaApi';

const SHOWN = 5;
// A command has two records, so this many rows always hold the last five.
const READ = SHOWN * 2;

const RESULTS: Record<string, string> = {
  success: 'Sent',
  failure: 'Not sent',
  unconfirmed: 'Unconfirmed',
  requested: 'Result unknown',
};

interface AuditRecord {
  _id: string;
  timestamp: string;
  status: string;
  user?: { email?: string };
  resource?: { id?: string };
  details?: { command_id?: string; command?: string };
}

interface Command {
  id: string;
  at: Date;
  who: string;
  command: string;
  status: string;
}

/** The API writes UTC times without saying so; a browser would read them as local. */
const utc = (timestamp: string) => new Date(/(Z|[+-]\d\d:\d\d)$/.test(timestamp) ? timestamp : `${timestamp}Z`);

/** One entry per command, newest first: each has a "requested" record and, after it, the result. */
function commandsOf(records: AuditRecord[], deviceId: string): Command[] {
  const commands = new Map<string, Command>();
  for (const record of records) {
    if (record.resource?.id !== deviceId) continue;
    const id = record.details?.command_id ?? record._id;
    const at = utc(record.timestamp);
    const known = commands.get(id);
    commands.set(id, {
      id,
      at: known && known.at < at ? known.at : at,
      who: record.user?.email ?? '',
      command: record.details?.command ?? '',
      status: known && record.status === 'requested' ? known.status : record.status,
    });
  }
  return [...commands.values()].sort((a, b) => b.at.getTime() - a.at.getTime()).slice(0, SHOWN);
}

export function DeviceCommandHistory({ deviceId, reload }: { deviceId: string; reload: number }) {
  const [commands, setCommands] = useState<Command[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let current = true;
    tesaApi
      .get(`/logs/audit?action=device.command&resource_type=device&resource_id=${encodeURIComponent(deviceId)}&limit=${READ}`)
      .then((response) => {
        if (!current) return;
        setCommands(commandsOf(response.data?.audit_logs ?? [], deviceId));
        setFailed(false);
      })
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
    };
  }, [deviceId, reload]);

  return (
    <Card>
      <CardHeader className="flex-col items-start justify-center gap-1 py-4">
        <CardTitle>Recent commands</CardTitle>
        <CardDescription>The last {SHOWN} for this device, from the audit log.</CardDescription>
      </CardHeader>
      <CardContent>
        {failed ? (
          <p className="text-sm text-muted-foreground">Recent commands could not be loaded.</p>
        ) : commands === null ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : commands.length === 0 ? (
          <p className="text-sm text-muted-foreground">No commands for this device yet.</p>
        ) : (
          <ul className="divide-y divide-border">
            {commands.map((entry) => (
              <li key={entry.id} className="flex flex-col gap-1 py-2 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-muted-foreground">
                    {format(entry.at, 'd MMM yyyy HH:mm:ss')} · {entry.who}
                  </span>
                  <span className="font-medium">{RESULTS[entry.status] ?? entry.status}</span>
                </div>
                <code className="break-all font-mono">{entry.command}</code>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
