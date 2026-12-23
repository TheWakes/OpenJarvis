import { describe, expect, it, vi } from 'vitest';
import {
  createPushToTalkHandlers,
  isAwaitingApproval,
  voiceAutomationRequest,
  voiceStateFor,
} from './voiceInteraction';

describe('push-to-talk interaction guards', () => {
  it('starts on pointer down and stops on release', () => {
    const start = vi.fn();
    const stop = vi.fn();
    const cancel = vi.fn();
    const handlers = createPushToTalkHandlers({
      start,
      stop,
      cancel,
      isRecording: () => true,
    });

    handlers.onPointerDown();
    handlers.onPointerUp();

    expect(start).toHaveBeenCalledOnce();
    expect(stop).toHaveBeenCalledOnce();
    expect(cancel).not.toHaveBeenCalled();
  });

  it('cancels a release while microphone startup is still pending', () => {
    const cancel = vi.fn();
    const handlers = createPushToTalkHandlers({
      start: vi.fn(),
      stop: vi.fn(),
      cancel,
      isRecording: () => false,
    });

    handlers.onPointerUp();
    handlers.onPointerCancel();

    expect(cancel).toHaveBeenCalledTimes(2);
  });

  it('builds an explicit consequential approval request', () => {
    expect(voiceAutomationRequest('  inspect status  ')).toEqual({
      description: 'inspect status',
      steps: [{ action: 'voice_command', command: 'inspect status' }],
      consequential: true,
    });
  });

  it('maps visible voice states and approval status', () => {
    expect(voiceStateFor('recording', 'idle', false, false)).toBe('listening');
    expect(voiceStateFor('transcribing', 'idle', false, false)).toBe('processing');
    expect(voiceStateFor('idle', 'idle', false, true)).toBe('awaiting confirmation');
    expect(voiceStateFor('idle', 'speaking', false, false)).toBe('speaking');
    expect(voiceStateFor('idle', 'idle', true, false)).toBe('error');
    expect(isAwaitingApproval({ state: 'awaiting_approval' })).toBe(true);
  });
});
