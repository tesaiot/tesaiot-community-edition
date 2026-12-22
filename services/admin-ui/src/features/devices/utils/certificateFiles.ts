/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * The files of a newly issued certificate. The issue answers describe the
 * certificate and link to the files, so the PEM text is read from those links.
 */
import authFetch from '@/utils/auth-fetch';

export type PemKind = 'CERTIFICATE' | 'PRIVATE KEY' | 'PUBLIC KEY';

/** The PEM text in a value, or '' when it holds none of that kind. */
export function pemText(value: unknown, kind: PemKind): string {
  const text = Array.isArray(value)
    ? value.filter((item) => typeof item === 'string').join('\n')
    : value;
  if (typeof text !== 'string') return '';
  return new RegExp(`-----BEGIN [A-Z0-9 ]*${kind}-----`).test(text) ? text : '';
}

/** One file to save: the text already held, else what the link answers. Throws the reason. */
export async function loadCertificateFile(
  held: string,
  url: string | undefined,
  kind: PemKind,
  filename: string,
): Promise<{ content: string; filename: string }> {
  if (held) return { content: held, filename };
  if (!url) throw new Error('not provided');

  const response = await authFetch(url);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.message || body.error || `HTTP ${response.status}`);
  }
  const text = await response.text();

  // a policy may have the key delivered encrypted, as a JSON file of its own name
  if (response.headers.get('X-Key-Encrypted') === 'true' && text.trim().startsWith('{')) {
    const disposition = response.headers.get('Content-Disposition') || '';
    const served = disposition.match(/filename="?([^";]+)"?/i)?.[1];
    return { content: text, filename: served || `${filename}.encrypted.json` };
  }

  const content = pemText(text, kind);
  if (!content) throw new Error('the server sent no PEM text');
  return { content, filename };
}
