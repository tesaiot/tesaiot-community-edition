/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 */

/** A stored reading as a grid row. What the device did not send stays empty. */
export const seedRow = (t: any, device: any) => ({
  id: `${device.id}-${t.timestamp}`,
  deviceId: device.id,
  deviceName: device.name,
  timestamp: t.timestamp,
  temperature: t.temperature,
  humidity: t.humidity,
  pressure: t.pressure,
  voltage: t.voltage,
  current: t.current,
  status: device.status,
  batteryLevel: typeof t.battery === 'number' ? t.battery : undefined,
  signalStrength: typeof t.rssi === 'number' ? t.rssi : undefined,
  location: device.location || 'Unknown',
});
