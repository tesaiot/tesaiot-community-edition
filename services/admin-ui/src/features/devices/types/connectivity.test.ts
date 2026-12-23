import { describe, expect, it } from 'vitest';
import { connectivity, countOnline } from './connectivity';

describe('connectivity', () => {
  it('follows the link, not the time a device was last seen', () => {
    const justSeen = new Date().toISOString();
    expect(connectivity({ status: 'active', connection_status: 'disconnected', last_seen: justSeen } as any)).toBe('offline');
    expect(connectivity({ status: 'active', connectionStatus: 'connected', lastSeen: null } as any)).toBe('online');
    expect(connectivity({ status: 'active' } as any)).toBe('offline');
  });

  it('keeps a lifecycle state that matters', () => {
    expect(connectivity({ status: 'suspended', connectionStatus: 'connected' })).toBe('suspended');
  });

  it('counts the rows of an API list that are online', () => {
    const rows = [
      { status: 'active', connection_status: 'connected' },
      { status: 'active', connection_status: 'online' },
      { status: 'active', connection_status: 'disconnected' },
      { status: 'suspended', connection_status: 'connected' },
    ];
    expect(countOnline(rows)).toBe(2);
  });
});
