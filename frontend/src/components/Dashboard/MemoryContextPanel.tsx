import { useState } from 'react';
import { Database, RefreshCw, Trash2 } from 'lucide-react';
import {
  deleteAllMemory,
  fetchAutomationTasks,
  getMemoryStats,
  searchMemory,
  type AutomationTask,
  type MemorySearchResult,
  type MemoryStats,
} from '../../lib/api';
import { useAppStore } from '../../lib/store';

export function MemoryContextPanel() {
  const activeId = useAppStore((s) => s.activeId);
  const conversations = useAppStore((s) => s.conversations);
  const activeConversation = conversations.find((conversation) => conversation.id === activeId);
  const [query, setQuery] = useState('');
  const [memory, setMemory] = useState<MemorySearchResult[]>([]);
  const [stats, setStats] = useState<MemoryStats | null>(null);
  const [tasks, setTasks] = useState<AutomationTask[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const refreshContext = async () => {
    setLoading(true);
    setError(null);
    try {
      const [memoryStats, taskHistory] = await Promise.all([
        getMemoryStats(),
        fetchAutomationTasks(),
      ]);
      setStats(memoryStats);
      setTasks(taskHistory);
      if (query.trim()) setMemory(await searchMemory(query.trim(), 5));
      else setMemory([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Context refresh failed');
    } finally {
      setLoading(false);
    }
  };

  const deleteMemory = async () => {
    if (!window.confirm('Delete all saved memory? This cannot be undone.')) return;
    setError(null);
    try {
      await deleteAllMemory();
      setMemory([]);
      setStats((current) => current ? { ...current, entries: 0 } : current);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Memory deletion failed');
    }
  };

  return (
    <section className="hud-panel p-4 mb-4" aria-label="Memory and context">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Database size={14} style={{ color: 'var(--color-accent)' }} />
          <h2 className="hud-label">Memory &amp; Context</h2>
        </div>
        <div className="flex items-center gap-1">
          <button type="button" aria-label="Refresh context" onClick={() => void refreshContext()} disabled={loading} className="p-1.5 rounded cursor-pointer disabled:opacity-40">
            <RefreshCw size={13} />
          </button>
          <button type="button" aria-label="Delete saved memory" onClick={() => void deleteMemory()} className="p-1.5 rounded cursor-pointer">
            <Trash2 size={13} style={{ color: 'var(--color-error)' }} />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-2 text-xs">
        <div>
          <span className="hud-label">Active session</span>
          <p className="mt-1 truncate" style={{ color: 'var(--color-text)' }}>
            {activeConversation?.title || (activeId ? activeId : 'No active session')}
          </p>
          <p className="text-[10px]" style={{ color: 'var(--color-text-secondary)' }}>
            {activeConversation ? `${activeConversation.messages.length} current messages` : 'Current-session context unavailable'}
          </p>
        </div>
        <div>
          <span className="hud-label">Saved memory</span>
          <p className="mt-1" style={{ color: 'var(--color-text)' }}>
            {stats ? `${stats.entries} entries` : 'Not loaded'}
          </p>
          <p className="text-[10px]" style={{ color: 'var(--color-text-secondary)' }}>Only loaded after refresh</p>
        </div>
        <div>
          <span className="hud-label">Task history</span>
          <p className="mt-1" style={{ color: 'var(--color-text)' }}>
            {tasks.length ? `${tasks.length} historical tasks` : 'Not loaded'}
          </p>
          <p className="text-[10px]" style={{ color: 'var(--color-text-secondary)' }}>Historical status only</p>
        </div>
      </div>

      <div className="flex gap-2 mt-3">
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search approved memory explicitly"
          aria-label="Memory search query"
          className="flex-1 rounded-lg px-2 py-1.5 text-xs"
          style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
        />
      </div>

      {error && <p className="text-xs mt-2" style={{ color: 'var(--color-error)' }}>{error}</p>}
      {memory.length > 0 && (
        <div className="mt-3 space-y-2">
          <span className="hud-label">Approved memory results</span>
          {memory.map((item, index) => (
            <div key={`${item.content}-${index}`} className="rounded-lg p-2 text-xs" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}>
              {item.content}
            </div>
          ))}
        </div>
      )}
      {tasks.length > 0 && (
        <div className="mt-3 space-y-1">
          <span className="hud-label">Historical automation outcomes</span>
          {tasks.slice(0, 3).map((task) => (
            <p key={task.task_id} className="text-xs truncate" style={{ color: 'var(--color-text-secondary)' }}>
              [Historical] {task.description} — {task.state}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}
