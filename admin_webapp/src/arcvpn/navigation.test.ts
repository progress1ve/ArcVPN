import { describe, expect, it, vi, afterEach } from 'vitest';
import { destinations, effectivePermissions, routePermissions } from './navigation';
import { getJson } from './api';

describe('ArcVPN admin scopes', () => {
  it('only enables supported routes even for a wildcard', () => {
    const enabled = effectivePermissions(['*']);
    expect(enabled).not.toContain('*:*');
    for (const item of destinations) {
      expect(enabled).toContain(item.permission);
      expect(enabled).toContain(routePermissions.get(item.to.split('?')[0]));
    }
    expect(effectivePermissions(null)).toEqual([]);
    expect(effectivePermissions(['unknown'])).toEqual([]);
  });
  it('separates viewing, replying and managing', () => {
    expect(effectivePermissions(['support.read', 'support.reply'])).toEqual([
      'tickets:read',
      'tickets:reply',
    ]);
    const view = effectivePermissions(['overview.read', 'support.read']);
    expect(view).toContain('users:read');
    expect(view).toContain('settings:read');
    for (const grant of [
      'settings:manage',
      'tickets:reply',
      'roles:manage',
      'subscriptions:manage',
      'expenses:manage',
      'nodes:preflight',
    ])
      expect(view).not.toContain(grant);
    expect(effectivePermissions(['nodes.diagnose'])).not.toContain('nodes:preflight');
  });
});

describe('Safe subscription retry', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });
  it('retains the saved numeric key for a retry without exposing other fields', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: 'panel_sync_failed',
            term_saved: true,
            key_id: 5,
            expires_at: '2027-01-03',
            detail: 'private',
          }),
          { status: 502 },
        ),
      ),
    );
    const err = await getJson('/api/admin/users/100/subscription').catch((e) => e);
    expect(err.data).toEqual({
      error: 'panel_sync_failed',
      term_saved: true,
      key_id: 5,
      expires_at: '2027-01-03',
    });
  });
});
