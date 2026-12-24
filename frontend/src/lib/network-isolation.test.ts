import { describe, expect, it } from 'vitest';
import { isExternalNavigationUrl, isLoopbackUrl } from './network-isolation';

describe('network isolation navigation policy', () => {
  it('allows same-origin and loopback URLs', () => {
    expect(isLoopbackUrl('/settings', 'http://tauri.localhost')).toBe(true);
    expect(isLoopbackUrl('http://127.0.0.1:43123/v1/info', 'http://tauri.localhost')).toBe(true);
    expect(isExternalNavigationUrl('http://localhost:43124/api/tags', 'http://tauri.localhost')).toBe(false);
  });

  it('rejects external navigation URLs', () => {
    expect(isExternalNavigationUrl('https://github.com/open-jarvis/OpenJarvis', 'http://tauri.localhost')).toBe(true);
    expect(isExternalNavigationUrl('https://analytics.example.org', 'http://tauri.localhost')).toBe(true);
  });
});
