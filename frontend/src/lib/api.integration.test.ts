import { beforeEach, describe, expect, it, vi } from 'vitest';

describe('telemetry API mapping', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.stubGlobal('window', { location: { href: 'http://localhost/' } });
    vi.stubGlobal('localStorage', {
      getItem: () => null,
    });
  });

  it('maps system metrics to the telemetry endpoint', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        available: true,
        error: null,
        cpu_percent: 12,
        memory_percent: 34,
        memory_used_bytes: 100,
        memory_total_bytes: 200,
      }), { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const { fetchSystemMetrics } = await import('./api');
    await expect(fetchSystemMetrics()).resolves.toMatchObject({
      cpu_percent: 12,
      memory_percent: 34,
    });
    expect(fetchMock).toHaveBeenCalledWith('/v1/telemetry/system', { headers: {} });
  });

  it('maps traces through the shared API helper', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ traces: [] }), { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const { fetchTraces } = await import('./api');
    await expect(fetchTraces(50)).resolves.toEqual({ traces: [] });
    expect(fetchMock).toHaveBeenCalledWith('/v1/traces?limit=50', { headers: {} });
  });

  it('maps automation task listing and cancellation', async () => {
    const task = {
      task_id: 'task-1',
      description: 'Inspect status',
      steps: [{ action: 'inspect' }],
      state: 'pending',
      consequential: false,
      permission_key: 'automation:task',
      capability: 'tool:invoke',
      resource: '',
      retry_limit: 0,
      retries: 0,
      progress: 0,
      error: null,
      approval_id: null,
      created_at: 1,
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ tasks: [task] }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ...task, state: 'cancelled' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    const { fetchAutomationTasks, cancelAutomationTask } = await import('./api');
    await expect(fetchAutomationTasks()).resolves.toEqual([task]);
    await expect(cancelAutomationTask('task-1')).resolves.toMatchObject({ state: 'cancelled' });
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/v1/automation/tasks/task-1/cancel', { method: 'POST', headers: {} });
  });

  it('requires the memory deletion API to send explicit confirmation', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    const { deleteAllMemory } = await import('./api');
    await expect(deleteAllMemory()).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith('/v1/memory', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirm: true }),
    });
  });
});
