import { useCallback, useEffect, useRef, useState } from "react";

type Recording = { blob: Blob | null; seconds: number };

/**
 * One microphone recording at a time. `stop()` resolves once the recorder has
 * flushed its audio, so callers can analyze the answer right after stopping.
 */
export function useRecorder(onFinished: (questionIndex: number, recording: Recording) => void) {
  const [recordingIndex, setRecordingIndex] = useState<number | null>(null);
  const [seconds, setSeconds] = useState(0);
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const stopPromise = useRef<Promise<Blob | null> | null>(null);
  const timer = useRef<ReturnType<typeof setInterval>>(undefined);
  const elapsed = useRef(0);
  const finished = useRef(onFinished);
  finished.current = onFinished;

  const stop = useCallback(async (): Promise<Blob | null> => {
    const active = recorder.current;
    if (!active) return null;
    const pending = stopPromise.current;
    if (active.state !== "inactive") active.stop();
    clearInterval(timer.current);
    return pending || null;
  }, []);

  const start = useCallback(async (questionIndex: number) => {
    if (recorder.current && recorder.current.state !== "inactive") await stop();
    const media = stream.current ?? await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.current = media;
    const chunks: Blob[] = [];
    const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "";
    const next = new MediaRecorder(media, mimeType ? { mimeType } : undefined);
    recorder.current = next;
    let resolveStop: (blob: Blob | null) => void = () => {};
    stopPromise.current = new Promise((resolve) => { resolveStop = resolve; });
    next.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    next.onstop = () => {
      const blob = chunks.length ? new Blob(chunks, { type: mimeType || "audio/webm" }) : null;
      media.getTracks().forEach((track) => track.stop());
      if (stream.current === media) stream.current = null;
      if (recorder.current === next) {
        recorder.current = null;
        stopPromise.current = null;
        setRecordingIndex(null);
      }
      clearInterval(timer.current);
      finished.current(questionIndex, { blob, seconds: elapsed.current });
      resolveStop(blob);
    };
    next.start();
    elapsed.current = 0;
    setSeconds(0);
    setRecordingIndex(questionIndex);
    clearInterval(timer.current);
    timer.current = setInterval(() => {
      elapsed.current += 1;
      setSeconds(elapsed.current);
    }, 1000);
  }, [stop]);

  /** Stop recording and release the microphone. */
  const release = useCallback(async () => {
    await stop();
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
  }, [stop]);

  useEffect(() => () => {
    clearInterval(timer.current);
    if (recorder.current?.state !== "inactive") recorder.current?.stop();
    stream.current?.getTracks().forEach((track) => track.stop());
  }, []);

  return { recordingIndex, seconds, start, stop, release };
}
