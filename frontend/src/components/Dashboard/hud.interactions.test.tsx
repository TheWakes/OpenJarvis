// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  speechState: 'idle' as 'idle' | 'recording' | 'transcribing',
  speechAvailable: true,
  speechError: null as string | null,
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
  cancelRecording: vi.fn(),
  createAutomationTask: vi.fn(),
  fetchAutomationTasks: vi.fn(),
  cancelAutomationTask: vi.fn(),
  fetchPendingApprovals: vi.fn(),
  approveAction: vi.fn(),
  denyAction: vi.fn(),
  getMemoryStats: vi.fn(),
  searchMemory: vi.fn(),
  fetchMemoryTasks: vi.fn(),
  deleteAllMemory: vi.fn(),
  updateSettings: vi.fn(),
  speak: vi.fn(),
  stopSpeaking: vi.fn(),
  appState: {
    activeId: 'session-1',
    conversations: [{
      id: 'session-1',
      title: 'Current session',
      createdAt: 1,
      updatedAt: 2,
      model: 'mock',
      messages: [{ id: 'm1', role: 'user', content: 'hello', timestamp: 1 }],
    }],
    settings: { voiceOutputEnabled: false },
  },
  ttsState: 'idle' as 'idle' | 'loading' | 'speaking',
  ttsError: null as string | null,
}));

vi.mock('../../hooks/useSpeech', () => ({
  useSpeech: () => ({
    state: mocks.speechState,
    error: mocks.speechError,
    available: mocks.speechAvailable,
    startRecording: mocks.startRecording,
    stopRecording: mocks.stopRecording,
    cancelRecording: mocks.cancelRecording,
  }),
}));

vi.mock('../../lib/api', () => ({
  createAutomationTask: mocks.createAutomationTask,
  fetchAutomationTasks: mocks.fetchAutomationTasks,
  cancelAutomationTask: mocks.cancelAutomationTask,
  fetchPendingApprovals: mocks.fetchPendingApprovals,
  approveAction: mocks.approveAction,
  denyAction: mocks.denyAction,
  getMemoryStats: mocks.getMemoryStats,
  searchMemory: mocks.searchMemory,
  deleteAllMemory: mocks.deleteAllMemory,
}));

vi.mock('../../lib/tts', () => ({
  useTtsStore: (selector: (state: unknown) => unknown) => selector({
    state: mocks.ttsState,
    error: mocks.ttsError,
    speak: mocks.speak,
    stop: mocks.stopSpeaking,
  }),
}));

vi.mock('../../lib/store', () => ({
  useAppStore: (selector: (state: unknown) => unknown) => selector({
    ...mocks.appState,
    updateSettings: mocks.updateSettings,
  }),
}));

import { ApprovalBell } from '../ApprovalBell';
import { AutomationTaskQueue } from './AutomationTaskQueue';
import { MemoryContextPanel } from './MemoryContextPanel';
import { VoiceCommandPanel } from './VoiceCommandPanel';

beforeEach(() => {
  vi.clearAllMocks();
  mocks.speechState = 'idle';
  mocks.speechAvailable = true;
  mocks.speechError = null;
  mocks.ttsState = 'idle';
  mocks.ttsError = null;
  mocks.appState.settings.voiceOutputEnabled = false;
  mocks.createAutomationTask.mockResolvedValue({
    task_id: 'task-1',
    description: 'inspect status',
    steps: [{ action: 'voice_command' }],
    state: 'awaiting_approval',
    consequential: true,
    permission_key: 'automation:task',
    capability: 'tool:invoke',
    resource: '',
    retry_limit: 0,
    retries: 0,
    progress: 0,
    error: null,
    approval_id: 'approval-1',
    created_at: 1,
  });
  mocks.stopRecording.mockResolvedValue('inspect status');
  mocks.fetchAutomationTasks.mockResolvedValue([]);
  mocks.fetchPendingApprovals.mockResolvedValue([]);
  mocks.getMemoryStats.mockResolvedValue({ entries: 1, backend: 'mock' });
  mocks.searchMemory.mockResolvedValue([{ content: 'approved fact', score: 1, metadata: {} }]);
  mocks.deleteAllMemory.mockResolvedValue(undefined);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('rendered HUD voice interactions', () => {
  it('starts and releases push-to-talk without invoking automation', async () => {
    const { rerender } = render(<VoiceCommandPanel />);
    const button = screen.getByRole('button', { name: 'Push to talk' });

    fireEvent.pointerDown(button);
    expect(mocks.startRecording).toHaveBeenCalledOnce();

    mocks.speechState = 'recording';
    rerender(<VoiceCommandPanel />);
    fireEvent.pointerUp(screen.getByRole('button', { name: 'Push to talk' }));

    expect(mocks.stopRecording).toHaveBeenCalledOnce();
    expect(mocks.createAutomationTask).not.toHaveBeenCalled();
  });

  it('keeps the microphone unavailable after permission denial', () => {
    mocks.speechAvailable = false;
    mocks.speechError = 'Microphone access denied';
    render(<VoiceCommandPanel />);

    expect(screen.getByRole('button', { name: 'Push to talk' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('Microphone access denied')).toBeTruthy();
  });

  it('allows transcript editing and explicit approval submission', async () => {
    render(<VoiceCommandPanel />);
    const transcript = screen.getByRole('textbox', { name: 'Recognized voice command' });
    fireEvent.change(transcript, { target: { value: 'inspect status' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit for approval' }));

    await waitFor(() => expect(mocks.createAutomationTask).toHaveBeenCalledWith({
      description: 'inspect status',
      steps: [{ action: 'voice_command', command: 'inspect status' }],
      consequential: true,
    }));
    expect(await screen.findByText('Awaiting explicit approval')).toBeTruthy();
  });

  it('cancels transcript and stops speaking', () => {
    mocks.ttsState = 'speaking';
    render(<VoiceCommandPanel />);
    const transcript = screen.getByRole('textbox', { name: 'Recognized voice command' });
    fireEvent.change(transcript, { target: { value: 'cancel me' } });
    fireEvent.click(screen.getByRole('button', { name: 'Stop speaking' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel voice command' }));

    expect(mocks.stopSpeaking).toHaveBeenCalled();
    expect(mocks.cancelRecording).toHaveBeenCalled();
    expect((screen.getByRole('textbox', { name: 'Recognized voice command' }) as HTMLTextAreaElement).value).toBe('');
  });
});

describe('rendered HUD queue and memory interactions', () => {
  it('approves a visible approval queue item without executing it', async () => {
    mocks.fetchPendingApprovals.mockResolvedValue([{
      id: 'approval-1',
      action_type: 'automation_task',
      description: 'inspect status',
      payload: { task_id: 'task-1' },
      permission_key: 'automation:task',
      tier: 'high',
      status: 'pending',
      created_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 60000).toISOString(),
    }]);
    render(<ApprovalBell />);

    fireEvent.click(screen.getByRole('button', { name: 'Agent approvals' }));
    await screen.findByText('inspect status');
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));

    await waitFor(() => expect(mocks.approveAction).toHaveBeenCalledWith('approval-1'));
    expect(mocks.cancelAutomationTask).not.toHaveBeenCalled();
  });

  it('cancels a visible task and refreshes memory context explicitly', async () => {
    const task = {
      task_id: 'task-1',
      description: 'inspect status',
      steps: [],
      state: 'pending',
      consequential: true,
      permission_key: 'automation:task',
      capability: 'tool:invoke',
      resource: '',
      retry_limit: 0,
      retries: 0,
      progress: 0,
      error: null,
      approval_id: 'approval-1',
      created_at: 1,
    };
    mocks.fetchAutomationTasks.mockResolvedValue([task]);
    mocks.cancelAutomationTask.mockResolvedValue({ ...task, state: 'cancelled' });
    render(<AutomationTaskQueue />);
    await screen.findByText('inspect status');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel inspect status' }));
    expect(mocks.cancelAutomationTask).toHaveBeenCalledWith('task-1');

    render(<MemoryContextPanel />);
    fireEvent.change(screen.getByRole('textbox', { name: 'Memory search query' }), { target: { value: 'approved' } });
    fireEvent.click(screen.getByRole('button', { name: 'Refresh context' }));
    await screen.findByText('approved fact');
    expect(mocks.searchMemory).toHaveBeenCalledWith('approved', 5);
  });

  it('requires confirmation before deleting saved memory', async () => {
    vi.stubGlobal('confirm', vi.fn(() => false));
    render(<MemoryContextPanel />);
    fireEvent.click(screen.getByRole('button', { name: 'Delete saved memory' }));
    expect(mocks.deleteAllMemory).not.toHaveBeenCalled();

    vi.stubGlobal('confirm', vi.fn(() => true));
    fireEvent.click(screen.getByRole('button', { name: 'Delete saved memory' }));
    await waitFor(() => expect(mocks.deleteAllMemory).toHaveBeenCalledOnce());
  });
});
