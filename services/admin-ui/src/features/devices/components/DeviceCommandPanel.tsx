/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Send a command to one device: POST /devices/<id>/commands/config.
 */

import { useState } from 'react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import { useAuth } from '@/hooks/useAuth';
import { tesaApi } from '@/services/api/tesaApi';
import { DeviceCommandHistory } from './DeviceCommandHistory';

/** The API's limit: what a device and TESAIoT Scene can take. */
const MAX_BYTES = 255;

type Result = { kind: 'sent' } | { kind: 'not_sent' | 'unconfirmed'; reason: string };

const TITLES: Record<Result['kind'], string> = {
  sent: 'Sent',
  not_sent: 'Not sent',
  unconfirmed: 'Unconfirmed',
};
const VARIANTS = { sent: 'success', not_sent: 'destructive', unconfirmed: 'warning' } as const;

/** Whether this user may update devices, which is what sending a command takes. */
export function useCanSendCommands(): boolean {
  const { user } = useAuth();
  return Boolean(user?.permissions?.devices_manage);
}

/** The size the command will have when published, or null if it is not a JSON object. */
function commandBytes(text: string): number | null {
  try {
    const value: unknown = JSON.parse(text);
    if (value === null || typeof value !== 'object' || Array.isArray(value)) return null;
    return new TextEncoder().encode(JSON.stringify(value)).length;
  } catch {
    return null;
  }
}

/**
 * "Not sent" is only said when the server says so, or refused the request before
 * doing anything (4xx). Any other failure may have come after the message left.
 */
function failed(error: unknown): Result {
  const { response, message } = error as {
    response?: { status: number; data?: { code?: string; error?: string; message?: string } };
    message?: string;
  };
  const code = response?.data?.code;
  const refused = response !== undefined && response.status >= 400 && response.status < 500;
  if (refused || code === 'COMMAND_NOT_SENT' || code === 'AUDIT_UNAVAILABLE') {
    return {
      kind: 'not_sent',
      reason: response?.data?.error || response?.data?.message || `The server answered ${response?.status}.`,
    };
  }
  return {
    kind: 'unconfirmed',
    reason: response ? `The server answered ${response.status}.` : message || 'No answer from the server.',
  };
}

export function DeviceCommandPanel({ deviceId }: { deviceId: string }) {
  const canSend = useCanSendCommands();
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [finished, setFinished] = useState(0);

  if (!canSend) return null;

  const bytes = commandBytes(text);
  const ready = bytes !== null && bytes <= MAX_BYTES && !sending;

  const send = async () => {
    setSending(true);
    setResult(null);
    try {
      // The text itself, not a re-serialized object: JavaScript would round long numbers.
      await tesaApi.post(`/devices/${encodeURIComponent(deviceId)}/commands/config`, text);
      setResult({ kind: 'sent' });
    } catch (error) {
      setResult(failed(error));
    } finally {
      setSending(false);
      setFinished((count) => count + 1);
    }
  };

  return (
    <>
      <Card>
        <CardHeader className="flex-col items-start justify-center gap-1 py-4">
          <CardTitle>Send a command</CardTitle>
          <CardDescription>
            A JSON object published to device/{deviceId}/commands/config. The device must be connected to receive it.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Textarea
            aria-label="Command (JSON)"
            className="font-mono"
            rows={4}
            spellCheck={false}
            placeholder='{"led": 1}'
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setResult(null);
            }}
          />
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm text-muted-foreground">
              {text.trim() === '' || bytes === null
                ? 'Enter a JSON object, such as {"led": 1}'
                : `${bytes} / ${MAX_BYTES} bytes${bytes > MAX_BYTES ? ': too long' : ''}`}
            </span>
            <Button onClick={send} disabled={!ready}>
              {sending ? 'Sending…' : 'Send command'}
            </Button>
          </div>
          {result && (
            <Alert role="status" variant={VARIANTS[result.kind]} appearance="light" className="flex-col items-start gap-1">
              <AlertTitle>{TITLES[result.kind]}</AlertTitle>
              <AlertDescription>
                {result.kind === 'sent' &&
                  'The MQTT broker accepted the command. This does not mean the device has done it: check its telemetry.'}
                {result.kind === 'not_sent' && result.reason}
                {result.kind === 'unconfirmed' &&
                  `The command may or may not reach the device. Check its telemetry before sending it again. (${result.reason})`}
              </AlertDescription>
            </Alert>
          )}
        </CardContent>
      </Card>
      <DeviceCommandHistory deviceId={deviceId} reload={finished} />
    </>
  );
}
