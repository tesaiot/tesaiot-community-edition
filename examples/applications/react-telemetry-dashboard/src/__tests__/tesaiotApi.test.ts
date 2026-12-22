/**
 * Unit tests for the Community Edition API client.
 *
 * SPDX-License-Identifier: Apache-2.0
 * Copyright TESAIoT Platform contributors
 *
 * These cover the shape the CE port actually has: reads are JWT-authenticated
 * with a token the user pastes into the page, so a call makes one request and
 * sends that token as a Bearer header, and telemetry comes from
 * /api/v1/telemetry/unified/{id}, which is the endpoint CE exposes.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  configureApi,
  fetchAIResults,
  fetchDevices,
  fetchTelemetryData,
} from '../api/tesaiotApi';

const mockFetch = vi.fn();
global.fetch = mockFetch as unknown as typeof fetch;

const BASE = 'https://localhost:21000';

function queueJson(body: unknown, status = 200) {
  mockFetch.mockResolvedValueOnce({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  });
}

beforeEach(() => {
  mockFetch.mockReset();
  configureApi({ baseUrl: BASE, token: 'pasted-jwt' });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe('authentication', () => {
  it('sends the pasted token as a Bearer token on the one request it makes', async () => {
    queueJson({ data_points: [] });

    await fetchTelemetryData('device-001', '', '');

    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain('/api/v1/telemetry/unified/device-001');
    expect(init.headers.Authorization).toBe('Bearer pasted-jwt');
  });

  it('uses a newly pasted token for the next request', async () => {
    configureApi({ token: 'second-jwt' });
    queueJson([]);

    await fetchDevices();

    expect(mockFetch.mock.calls[0][1].headers.Authorization).toBe('Bearer second-jwt');
  });

  it('never calls the sign-in endpoint', async () => {
    queueJson({ data_points: [] });

    await fetchTelemetryData('device-001', '', '');

    for (const [url] of mockFetch.mock.calls) {
      expect(String(url)).not.toContain('/auth/login');
    }
  });

  it('refuses to read without a token and makes no request', async () => {
    configureApi({ token: '' });

    await expect(fetchDevices()).rejects.toThrow('CE reads require authentication');
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

describe('fetchTelemetryData', () => {
  it('asks CE for the unified endpoint with the requested limit', async () => {
    queueJson({ data_points: [] });

    await fetchTelemetryData('device-001', '', '', 25);

    const [url] = mockFetch.mock.calls[0];
    expect(url).toBe(`${BASE}/api/v1/telemetry/unified/device-001?limit=25`);
  });

  it('gives every point both timestamp and time', async () => {
    queueJson({
      data_points: [{ timestamp: '2026-09-06T00:00:00Z', temperature: 25.5 }],
    });

    const points = await fetchTelemetryData('device-001', '', '');

    expect(points).toHaveLength(1);
    expect(points[0].timestamp).toBe('2026-09-06T00:00:00Z');
    expect(points[0].time).toBe('2026-09-06T00:00:00Z');
  });

  it('surfaces a failed read instead of returning silently empty data', async () => {
    queueJson({ detail: 'nope' }, 500);

    // Telemetry propagates: an empty chart and a broken backend must not look
    // the same to the caller. fetchAIResults is the one that swallows, because
    // an install without AI fields is normal rather than an error.
    await expect(fetchTelemetryData('device-001', '', '')).rejects.toThrow('API Error (500)');
  });
});

describe('fetchAIResults', () => {
  it('is empty on an install with no AI fields, which is the CE default', async () => {
    queueJson({ data_points: [{ timestamp: '2026-09-06T00:00:00Z', temperature: 25 }] });

    await expect(fetchAIResults('device-001')).resolves.toEqual([]);
  });
});

describe('fetchDevices', () => {
  it('maps the bare array CE returns', async () => {
    queueJson([{ device_id: 'sensor-1', name: 'sensor-1' }]);

    const devices = await fetchDevices();

    expect(devices).toHaveLength(1);
    expect(devices[0].device_id).toBe('sensor-1');
  });
});
