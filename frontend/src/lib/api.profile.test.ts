import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const SETTINGS_KEY = 'openjarvis-settings';

class MemoryStorage {
  private store = new Map<string, string>();

  getItem(key: string): string | null {
    return this.store.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.store.set(key, value);
  }
}

beforeEach(() => {
  vi.resetModules();
  (globalThis as unknown as { localStorage: MemoryStorage }).localStorage =
    new MemoryStorage();
});

afterEach(() => {
  vi.unstubAllEnvs();
  (globalThis as unknown as { localStorage?: MemoryStorage }).localStorage =
    undefined;
});

describe('validation profile API base', () => {
  it('ignores production settings and uses the validation endpoint', async () => {
    vi.stubEnv('VITE_OPENJARVIS_VALIDATION_PROFILE', '1');
    vi.stubEnv('VITE_API_URL', 'http://127.0.0.1:8001');
    localStorage.setItem(SETTINGS_KEY, JSON.stringify({ apiUrl: 'http://127.0.0.1:8000' }));

    const { getBase } = await import('./api');

    expect(getBase()).toBe('http://127.0.0.1:8001');
  });

  it('keeps production settings behavior unchanged', async () => {
    vi.stubEnv('VITE_OPENJARVIS_VALIDATION_PROFILE', '');
    localStorage.setItem(SETTINGS_KEY, JSON.stringify({ apiUrl: 'http://127.0.0.1:8000' }));

    const { getBase } = await import('./api');

    expect(getBase()).toBe('http://127.0.0.1:8000');
  });
});
