import { useCallback, useEffect, useState } from 'react';
import { Check, Mic, MicOff, Square, Volume2, VolumeX, X } from 'lucide-react';
import { useSpeech } from '../../hooks/useSpeech';
import {
  createAutomationTask,
  type AutomationTask,
} from '../../lib/api';
import { useTtsStore } from '../../lib/tts';
import { useAppStore } from '../../lib/store';
import {
  createPushToTalkHandlers,
  isAwaitingApproval,
  voiceAutomationRequest,
  voiceStateFor,
} from './voiceInteraction';

type VoicePanelState = 'idle' | 'listening' | 'processing' | 'awaiting confirmation' | 'speaking' | 'error';

export function VoiceCommandPanel() {
  const [transcript, setTranscript] = useState('');
  const [task, setTask] = useState<AutomationTask | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const { state, error: speechError, available, startRecording, stopRecording, cancelRecording } = useSpeech();
  const voiceOutputEnabled = useAppStore((s) => s.settings.voiceOutputEnabled);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const ttsState = useTtsStore((s) => s.state);
  const ttsError = useTtsStore((s) => s.error);
  const speak = useTtsStore((s) => s.speak);
  const stopSpeaking = useTtsStore((s) => s.stop);

  const releaseMicrophone = useCallback(async () => {
    if (state !== 'recording') {
      cancelRecording();
      return;
    }
    try {
      const text = await stopRecording();
      if (text) setTranscript(text);
    } catch {
      // useSpeech exposes the failure state.
    }
  }, [state, stopRecording]);

  const pushToTalk = createPushToTalkHandlers({
    start: startRecording,
    stop: releaseMicrophone,
    cancel: cancelRecording,
    isRecording: () => state === 'recording',
  });

  const stateLabel: VoicePanelState = voiceStateFor(
    state,
    ttsState,
    !!(panelError || speechError || ttsError),
    isAwaitingApproval(task),
  );

  useEffect(() => {
    return () => cancelRecording();
  }, [cancelRecording]);

  const submitCommand = async () => {
    const command = transcript.trim();
    if (!command) return;
    setPanelError(null);
    try {
      const created = await createAutomationTask({
        ...voiceAutomationRequest(command),
      });
      setTask(created);
      if (voiceOutputEnabled) {
        await speak(created.task_id, 'Your command is awaiting approval.');
      }
    } catch (err) {
      setPanelError(err instanceof Error ? err.message : 'Voice command submission failed');
    }
  };

  const cancel = () => {
    cancelRecording();
    stopSpeaking();
    setTranscript('');
    setTask(null);
    setPanelError(null);
  };

  return (
    <section className="hud-panel p-4 mb-4" aria-label="Voice command controls">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="hud-label">Voice Command</h2>
          <p className="text-[10px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            Voice input never authorizes automation.
          </p>
        </div>
        <span className="text-[10px] uppercase tracking-wider" style={{ color: stateLabel === 'error' ? 'var(--color-error)' : 'var(--color-accent)' }}>
          {stateLabel}
        </span>
      </div>

      <div className="flex items-center gap-2">
        <button
          type="button"
          aria-label="Push to talk"
          disabled={!available || state === 'transcribing'}
          onPointerDown={pushToTalk.onPointerDown}
          onPointerUp={pushToTalk.onPointerUp}
          onPointerCancel={pushToTalk.onPointerCancel}
          className="flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-semibold cursor-pointer disabled:opacity-40"
          style={{
            background: state === 'recording' ? 'var(--color-error)' : 'var(--color-accent)',
            color: 'var(--color-bg)',
          }}
        >
          {state === 'recording' ? <Mic size={14} /> : <MicOff size={14} />}
          {state === 'recording' ? 'Release to stop' : 'Push to talk'}
        </button>
        {(transcript || task) && (
          <button type="button" aria-label="Cancel voice command" onClick={cancel} className="p-2 rounded-lg cursor-pointer" title="Cancel">
            <X size={14} style={{ color: 'var(--color-error)' }} />
          </button>
        )}
        <button
          type="button"
          aria-label={voiceOutputEnabled ? 'Mute voice output' : 'Unmute voice output'}
          onClick={() => updateSettings({ voiceOutputEnabled: !voiceOutputEnabled })}
          className="p-2 rounded-lg cursor-pointer"
          title={voiceOutputEnabled ? 'Mute voice output' : 'Unmute voice output'}
        >
          {voiceOutputEnabled ? <Volume2 size={14} /> : <VolumeX size={14} />}
        </button>
        {ttsState === 'speaking' && (
          <button type="button" aria-label="Stop speaking" onClick={stopSpeaking} className="p-2 rounded-lg cursor-pointer">
            <Square size={13} style={{ color: 'var(--color-error)' }} />
          </button>
        )}
      </div>

      {state === 'transcribing' && <p className="text-xs mt-3" style={{ color: 'var(--color-text-secondary)' }}>Processing audio…</p>}
      {(speechError || panelError || ttsError) && (
        <p className="text-xs mt-3" style={{ color: 'var(--color-error)' }}>{speechError || panelError || ttsError}</p>
      )}
      <textarea
        value={transcript}
        onChange={(event) => setTranscript(event.target.value)}
        placeholder="Recognized command appears here for review"
        aria-label="Recognized voice command"
        rows={2}
        className="w-full mt-3 rounded-lg p-2 text-sm resize-y"
        style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
      />
      <div className="flex items-center justify-between mt-2">
        <span className="text-[10px]" style={{ color: 'var(--color-text-secondary)' }}>
          {task ? 'Awaiting explicit approval' : 'Review and submit explicitly'}
        </span>
        <button
          type="button"
          onClick={() => void submitCommand()}
          disabled={!transcript.trim() || !!task || state === 'recording' || state === 'transcribing'}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer disabled:opacity-40"
          style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-accent)', border: '1px solid var(--color-border)' }}
        >
          <Check size={12} /> Submit for approval
        </button>
      </div>
    </section>
  );
}
