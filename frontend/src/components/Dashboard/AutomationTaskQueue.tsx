import { useCallback, useEffect, useState } from 'react';
import { Ban, ListTodo } from 'lucide-react';
import { cancelAutomationTask, fetchAutomationTasks } from '../../lib/api';
import type { AutomationState, AutomationTask } from '../../lib/api';

const STATE_LABELS: Record<AutomationState, string> = {
  pending: 'Pending',
  awaiting_approval: 'Awaiting approval',
  running: 'Running',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

const STATE_COLORS: Record<AutomationState, string> = {
  pending: 'var(--color-text-secondary)',
  awaiting_approval: 'var(--color-warning)',
  running: 'var(--color-accent)',
  completed: 'var(--color-success)',
  failed: 'var(--color-error)',
  cancelled: 'var(--color-text-secondary)',
};

export function AutomationTaskQueue() {
  const [tasks, setTasks] = useState<AutomationTask[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setTasks(await fetchAutomationTasks());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load automation tasks');
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(timer);
  }, [load]);

  const cancel = async (taskId: string) => {
    setCancelling(taskId);
    try {
      const updated = await cancelAutomationTask(taskId);
      setTasks((current) => current.map((task) => task.task_id === taskId ? updated : task));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to cancel task');
    } finally {
      setCancelling(null);
    }
  };

  return (
    <section className="hud-panel p-4 mb-4" aria-label="Automation task queue">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <ListTodo size={14} style={{ color: 'var(--color-accent)' }} />
          <h2 className="hud-label">Automation Queue</h2>
        </div>
        <span className="text-[10px]" style={{ color: 'var(--color-text-secondary)' }}>
          {tasks.length} task{tasks.length === 1 ? '' : 's'}
        </span>
      </div>
      {error && <p className="text-xs mb-2" style={{ color: 'var(--color-error)' }}>{error}</p>}
      {tasks.length === 0 ? (
        <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>No automation tasks submitted.</p>
      ) : (
        <div className="space-y-2">
          {tasks.map((task) => {
            const terminal = ['completed', 'failed', 'cancelled'].includes(task.state);
            return (
              <div key={task.task_id} className="rounded-lg p-3" style={{ background: 'var(--color-bg-tertiary)' }}>
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm truncate" style={{ color: 'var(--color-text)' }}>{task.description}</p>
                    <p className="text-[10px] mt-1" style={{ color: STATE_COLORS[task.state] }}>
                      {STATE_LABELS[task.state]}{task.state === 'running' ? ` · ${task.progress}%` : ''}
                    </p>
                  </div>
                  {!terminal && (
                    <button
                      type="button"
                      aria-label={`Cancel ${task.description}`}
                      title="Cancel task"
                      disabled={cancelling === task.task_id}
                      onClick={() => void cancel(task.task_id)}
                      className="p-1 rounded cursor-pointer disabled:opacity-40"
                    >
                      <Ban size={13} style={{ color: 'var(--color-error)' }} />
                    </button>
                  )}
                </div>
                {task.manual_review_required && (
                  <p className="text-[10px] mt-2" style={{ color: 'var(--color-warning)' }}>
                    Manual review required before any follow-up action.
                  </p>
                )}
                {task.error && <p className="text-[10px] mt-2" style={{ color: 'var(--color-error)' }}>{task.error}</p>}
                {task.state === 'running' && (
                  <div className="h-1 mt-2 rounded" style={{ background: 'var(--color-border)' }}>
                    <div className="h-1 rounded" style={{ width: `${task.progress}%`, background: 'var(--color-accent)' }} />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
