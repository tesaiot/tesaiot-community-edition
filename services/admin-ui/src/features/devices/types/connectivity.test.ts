import { describe, expect, it } from 'vitest';
import { countOnline } from './connectivity';

const now = Date.parse('2026-12-20T00:30:00Z');

describe('countOnline', () => {
  it('counts an active device seen lately, and not one long silent or never seen', () => {
    const rows = [
      { status: 'active', last_seen: '2026-12-20T00:29:00+00:00' },
      { status: 'active', last_seen: '2026-12-19T23:00:00+00:00' },
      { status: 'active' },
      { status: 'suspended', last_seen: '2026-12-20T00:29:00+00:00' },
    ];
    expect(countOnline(rows, now)).toBe(1);
  });
});
