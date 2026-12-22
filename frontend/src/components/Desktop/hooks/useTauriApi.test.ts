import { beforeEach, describe, expect, it, vi } from 'vitest';

describe('desktop command browser fallbacks', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.stubGlobal('window', { location: { href: 'http://localhost/' } });
    vi.stubGlobal('localStorage', { getItem: () => null });
  });

  it('uses the shared authenticated API for supported browser commands', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: 'ok' }), { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const { tauriInvoke } = await import('./useTauriApi');
    await expect(tauriInvoke('check_health')).resolves.toEqual({ status: 'ok' });
    expect(fetchMock).toHaveBeenCalledWith('/health', { headers: {} });
  });

  it('rejects unsupported browser lifecycle commands explicitly', async () => {
    const { tauriInvoke } = await import('./useTauriApi');
    await expect(tauriInvoke('run_jarvis_command')).rejects.toThrow(
      'No browser fallback for command: run_jarvis_command',
    );
  });

  it('passes start and stop lifecycle commands through Tauri', async () => {
    const invoke = vi.fn().mockResolvedValue('ok');
    vi.doMock('@tauri-apps/api/core', () => ({ invoke }));
    vi.stubGlobal('window', { __TAURI_INTERNALS__: {} });

    const { tauriInvoke } = await import('./useTauriApi');
    await expect(tauriInvoke('run_jarvis_command', {
      args: ['serve', '--port', '8000'],
    })).resolves.toBe('ok');
    await expect(tauriInvoke('run_jarvis_command', {
      args: ['stop'],
    })).resolves.toBe('ok');
    expect(invoke).toHaveBeenNthCalledWith(1, 'run_jarvis_command', {
      args: ['serve', '--port', '8000'],
    });
    expect(invoke).toHaveBeenNthCalledWith(2, 'run_jarvis_command', {
      args: ['stop'],
    });
    vi.doUnmock('@tauri-apps/api/core');
  });

  it('surfaces backend and command failures', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('unavailable', { status: 503, statusText: 'Unavailable' }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const { tauriInvoke } = await import('./useTauriApi');
    await expect(tauriInvoke('check_health')).rejects.toThrow('HTTP 503');

    vi.resetModules();
    const invoke = vi.fn().mockRejectedValue(new Error('command rejected'));
    vi.doMock('@tauri-apps/api/core', () => ({ invoke }));
    vi.stubGlobal('window', { __TAURI_INTERNALS__: {} });
    const tauri = await import('./useTauriApi');
    await expect(tauri.tauriInvoke('run_jarvis_command')).rejects.toThrow(
      'command rejected',
    );
    vi.doUnmock('@tauri-apps/api/core');
  });
});
