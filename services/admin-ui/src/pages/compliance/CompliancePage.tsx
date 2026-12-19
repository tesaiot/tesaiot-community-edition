/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Origin: TESAIoT Secure IoT Platform (relicensed subset for the Community Edition).
 */

import { ShieldCheck, Check, Minus, BookOpen } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';

// A self-assessment, not a measurement: list only what the source shows, and say where.
const IN_PLACE: Array<[string, string]> = [
  ['No shared default passwords; a production start refuses weak or placeholder secrets', 'scripts/generate-secrets.sh, services/api/api/core/config.py'],
  ['Account passwords are stored as bcrypt hashes', 'services/api/api/controllers/auth.py'],
  ['An account is locked after repeated failed sign-ins', 'services/api/api/controllers/auth.py'],
  ['A vulnerability disclosure policy is published', 'SECURITY.md'],
  ['Each device certificate is issued by Vault PKI with the device id set by the server', 'services/api/api/services/certificate_service.py'],
  ['Network-facing TLS listeners accept TLS 1.2 and 1.3', 'config/nginx, config/emqx, config/apisix'],
  ['Databases are not published; plain MQTT and management ports listen on the host only', 'docker-compose.yml'],
  ['Security response headers, a request size limit and a check on webhook addresses', 'services/api/api/__init__.py, services/api/api/utils/validation.py'],
  ['Dependency and image scanning run in CI', '.github/workflows/ci.yml'],
];

const NOT_IN_PLACE = [
  'Consent capture, privacy notice and telemetry disclosure screens',
  'Erasure and export of telemetry records',
  'Signed or digest-pinned container images',
  'A standalone threat model document',
  'Accredited penetration testing',
  'Updates, monitoring and a support window: for whoever runs this install',
  'Secure element and secure boot: for the device hardware',
];

export default function CompliancePage() {
  return (
    <div className="p-6 space-y-6 max-w-5xl mx-auto">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-3">
          <div className="rounded-lg bg-emerald-50 dark:bg-emerald-900/20 p-2">
            <ShieldCheck className="h-6 w-6 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Compliance</h1>
            <p className="text-sm text-muted-foreground">
              Controls related to ETSI EN 303 645 and the NCSA consumer IoT guidelines.
            </p>
          </div>
        </div>
        <Badge variant="outline">Self-assessment · not a certification</Badge>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">In the Community Edition source</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {IN_PLACE.map(([item, where]) => (
            <div key={item} className="flex gap-2">
              <Check className="h-4 w-4 mt-0.5 text-emerald-500 shrink-0" />
              <div>
                <p className="text-sm">{item}</p>
                <p className="text-xs text-muted-foreground break-all">{where}</p>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Not provided</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {NOT_IN_PLACE.map((item) => (
            <div key={item} className="flex gap-2">
              <Minus className="h-4 w-4 mt-0.5 text-amber-500 shrink-0" />
              <p className="text-sm">{item}</p>
            </div>
          ))}
        </CardContent>
      </Card>

      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <BookOpen className="h-4 w-4 text-emerald-500 shrink-0" />
        <span>
          Nobody outside the project has audited this list. Provision by provision:{' '}
          <code className="text-xs">docs/en/compliance-en-303-645-ncsa.md</code>
        </span>
      </p>
    </div>
  );
}
