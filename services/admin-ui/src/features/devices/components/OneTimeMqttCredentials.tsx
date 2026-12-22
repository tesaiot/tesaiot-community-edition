/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * The MQTT password of a Server-TLS device, shown the one time the API answers it.
 */
import React from 'react';
import { AlertTriangle, Copy, Download, Key } from 'lucide-react';
import { toast } from 'sonner';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

interface OneTimeMqttCredentialsProps {
  deviceName: string;
  deviceId: string;
  password: string;
  onDownload: (content: string, filename: string) => void;
}

export const OneTimeMqttCredentials: React.FC<OneTimeMqttCredentialsProps> = ({
  deviceName,
  deviceId,
  password,
  onDownload,
}) => {
  const copy = (value: string, done: string) => {
    navigator.clipboard.writeText(value);
    toast.success(done);
  };

  const download = () => {
    const credentials = `MQTT Credentials for Device: ${deviceName}\n` +
      `================================\n\n` +
      `Device ID (Username): ${deviceId}\n` +
      `Password: ${password}\n\n` +
      `MQTT Broker: mqtts://your-broker-address:8883\n` +
      `Authentication Mode: Server-TLS (Password-based)\n\n` +
      `Note: This password cannot be retrieved after closing this dialog.\n` +
      `Please store it securely.`;

    onDownload(credentials, `${deviceId}-mqtt-credentials.txt`);
    toast.success('Credentials file downloaded');
  };

  return (
    <>
      <Card>
        <CardContent className="pt-6">
          <h3 className="font-semibold mb-4 flex items-center gap-2">
            <Key className="h-4 w-4" />
            MQTT Credentials
          </h3>
          <div className="space-y-4">
            <div>
              <div className="text-sm text-muted-foreground mb-1">Username (Device ID)</div>
              <div className="flex items-center gap-2">
                <code className="flex-1 px-3 py-2 bg-muted rounded-md text-sm font-mono">{deviceId}</code>
                <Button variant="outline" size="sm" onClick={() => copy(deviceId, 'Device ID copied to clipboard')}>
                  <Copy className="h-4 w-4" />
                </Button>
              </div>
            </div>

            <div>
              <div className="text-sm text-muted-foreground mb-1">Password</div>
              <div className="flex items-center gap-2">
                <code className="flex-1 px-3 py-2 bg-muted rounded-md text-sm font-mono">{password}</code>
                <Button variant="outline" size="sm" onClick={() => copy(password, 'Password copied to clipboard')}>
                  <Copy className="h-4 w-4" />
                </Button>
              </div>
            </div>

            <div className="pt-4 border-t">
              <Button variant="outline" className="w-full" onClick={download}>
                <Download className="h-4 w-4 mr-2" />
                Download Credentials
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <Alert className="border-amber-200 bg-amber-50">
        <AlertTriangle className="h-4 w-4 text-amber-600" />
        <AlertDescription className="text-amber-800">
          <strong>Important:</strong> This password is shown only once and cannot be retrieved later.
          Please save it securely before closing this dialog.
        </AlertDescription>
      </Alert>
    </>
  );
};
