/*
 * TESA IoT Platform
 * Copyright (c) 2024-2025 Assoc. Prof. Wiroon Sriborrirux (BDH Corporation)
 * Managed by: Thai Embedded Systems Association (TESA)
 *
 * License: TESA Collaboration License (TESA-COLLABORATION-2025)
 * SPDX-FileCopyrightText: 2024-2025 Wiroon Sriborrirux
 * SPDX-License-Identifier: LicenseRef-TESA-Collaboration-2025
 *
 * Notice:
 * - The Owner retains all rights. TESA is authorized to use, modify, and
 *   deploy the code to build the AIoT Foundation Platform.
 * - Public redistribution or sublicensing requires prior written consent from
 *   the Owner.
 * - See LICENSES/TESA-COLLABORATION-2025.txt for full terms.
 *
 * Contact: sriborrirux@gmail.com
 */

/**
 * Copyright (c) 2024-2025 Assoc. Prof. Wiroon Sriborrirux, BDH Corporation
 * Licensed under the Apache License, Version 2.0
 * Managed by: Thai Embedded Systems Association (TESA)
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
/**
 * API key usage: the figures CE records for a key.
 */
import { useEffect, useState } from 'react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Badge } from '@/components/ui/badge';
import { authFetch } from '@/utils/auth-fetch';
import { format, parseISO } from 'date-fns';

interface ApiKeyUsageDialogProps {
  keyId: string;
  keyName?: string;
  expiresAt?: string | null;
  organizationId: string;
  onClose: () => void;
}

interface KeyUsage {
  usage_count?: number;
  status?: string;
  last_used?: string | null;
}

// the API stores these times in UTC without an offset
const when = (stamp: string) => format(parseISO(/(Z|[+-]\d\d:\d\d)$/.test(stamp) ? stamp : `${stamp}Z`), 'MMM d, yyyy HH:mm');

export function ApiKeyUsageDialog({
  keyId,
  keyName = 'API Key',
  expiresAt,
  organizationId,
  onClose,
}: ApiKeyUsageDialogProps) {
  const [usage, setUsage] = useState<KeyUsage | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setUsage(null);
    setFailed(false);
    authFetch(`/api/v1/organizations/${organizationId}/api-keys/${keyId}/metrics`)
      .then(async (response) => {
        if (!response.ok) throw new Error(response.statusText);
        setUsage(await response.json());
      })
      .catch(() => setFailed(true));
  }, [keyId, organizationId]);

  const rows: Array<[string, React.ReactNode]> = [
    ['Requests (all time)', usage?.usage_count ?? '-'],
    ['Last used', usage?.last_used ? when(usage.last_used) : usage ? 'Never' : '-'],
    ['Status', usage?.status ? <Badge variant={usage.status === 'active' ? 'default' : 'destructive'}>{usage.status}</Badge> : '-'],
    ['Expires', expiresAt ? when(expiresAt) : '-'],
  ];

  return (
    <Dialog open={true} onOpenChange={onClose}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>API Key Usage</DialogTitle>
          <DialogDescription>
            {failed ? 'The usage of this key could not be loaded' : `Recorded for "${keyName}"`}
          </DialogDescription>
        </DialogHeader>
        <dl className="space-y-3">
          {rows.map(([label, value]) => (
            <div key={label} className="flex items-center justify-between gap-4 text-sm">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="font-medium">{value}</dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}
