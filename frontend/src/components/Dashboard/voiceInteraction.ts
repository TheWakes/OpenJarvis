import type { AutomationTask } from '../../lib/api';

export interface PushToTalkCallbacks {
  start: () => void | Promise<void>;
  stop: () => void | Promise<void>;
  cancel: () => void;
  isRecording: () => boolean;
}

export function createPushToTalkHandlers(callbacks: PushToTalkCallbacks) {
  return {
    onPointerDown: () => void callbacks.start(),
    onPointerUp: () => void (callbacks.isRecording() ? callbacks.stop() : callbacks.cancel()),
    onPointerCancel: callbacks.cancel,
  };
}

export function voiceAutomationRequest(command: string): {
  description: string;
  steps: Array<Record<string, string>>;
  consequential: true;
} {
  return {
    description: command.trim(),
    steps: [{ action: 'voice_command', command: command.trim() }],
    consequential: true,
  };
}

export function voiceStateFor(
  speechState: 'idle' | 'recording' | 'transcribing',
  ttsState: 'idle' | 'loading' | 'speaking',
  hasError: boolean,
  awaitingApproval: boolean,
): 'idle' | 'listening' | 'processing' | 'awaiting confirmation' | 'speaking' | 'error' {
  if (ttsState === 'speaking') return 'speaking';
  if (hasError) return 'error';
  if (speechState === 'recording') return 'listening';
  if (speechState === 'transcribing') return 'processing';
  if (awaitingApproval) return 'awaiting confirmation';
  return 'idle';
}

export function isAwaitingApproval(task: Pick<AutomationTask, 'state'> | null): boolean {
  return task?.state === 'awaiting_approval';
}
