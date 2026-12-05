import { GlassButton } from "@zakisheriff/liquid-glass";
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../../../shared/lib/http";
import { announceStatus, confirmDecision, showToast } from "../../../shared/ui/feedback";
import { Icon } from "../../../shared/ui/Icon";
import { deleteMemory, loadMemories } from "../api";
import { memoryTypeLabel, type Memory } from "../model";

export function MemoryPanel({ sessionId, revision, onClose }: { sessionId: string | null; revision: number; onClose: () => void }) {
  const [memories, setMemories] = useState<Memory[]>([]);
  const [status, setStatus] = useState("Nothing saved yet.");
  const [reload, setReload] = useState(0);
  const [deleting, setDeleting] = useState<string | null>(null);
  const root = useRef<HTMLElement>(null);
  useEffect(() => { root.current?.querySelector<HTMLButtonElement>("button")?.focus(); }, []);
  useEffect(() => {
    const controller = new AbortController();
    setMemories([]);
    if (!sessionId) { setStatus("Nothing saved yet."); return; }
    setStatus("Loading saved memories…");
    void loadMemories(sessionId, controller.signal).then(({ memories }) => {
      if (controller.signal.aborted) return;
      setMemories(memories); setStatus(memories.length ? `${memories.length} saved ${memories.length === 1 ? "detail" : "details"}` : "Nothing saved yet.");
    }).catch(() => { if (!controller.signal.aborted) setStatus("Saved memories could not be loaded."); });
    return () => controller.abort();
  }, [sessionId, revision, reload]);
  async function forget(memory: Memory) {
    if (!await confirmDecision({ title: "Forget this detail?", message: memory.content, confirmLabel: "Forget detail", destructive: true })) return;
    setDeleting(memory.id);
    try { await deleteMemory(memory.id); setReload((value) => value + 1); announceStatus("Memory forgotten."); root.current?.querySelector<HTMLButtonElement>("button")?.focus(); }
    catch (error) { showToast(errorMessage(error, "Could not forget this detail."), { variant: "error" }); }
    finally { setDeleting(null); }
  }
  return <aside ref={root} id="agent-memory-dialog" className="assistant-side-panel" aria-labelledby="agent-memory-title">
    <header className="assistant-panel-header"><h2 id="agent-memory-title">Career Memory <span id="agent-memory-dialog-count" className="agent-memory-dialog-count">{memories.length}</span></h2><GlassButton id="close-agent-memory-dialog" size="sm" icon={<Icon name="close" />} aria-label="Close Career Memory" onClick={onClose} /></header>
    <p className="assistant-panel-description">Details from your conversations that personalize future answers.</p>
    <div className="assistant-panel-content"><div id="agent-memory-dialog-status" className="agent-memory-status" role="status">{status}</div><div id="agent-memory-dialog-list" className="agent-memory-list">
      {memories.map((memory) => <div key={memory.id} className="agent-memory-item"><div className="agent-memory-item-head"><span className="agent-memory-type">{memoryTypeLabel(memory.memory_type)}</span><button type="button" className="agent-memory-delete glass" disabled={deleting === memory.id} title="Forget this detail" aria-label={`Forget ${memory.content}`} onClick={() => void forget(memory)}>×</button></div><div className="agent-memory-text">{memory.content}</div></div>)}
    </div></div>
  </aside>;
}
