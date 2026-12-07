import { GlassButton, GlassCard } from "@zakisheriff/liquid-glass";
import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../shared/lib/http";
import { renderMarkdown } from "../../shared/lib/markdown";
import { emit } from "../../shared/events";
import { useTabEnter } from "../../shared/lib/navigation";
import { showToast } from "../../shared/ui/feedback";
import { Icon } from "../../shared/ui/Icon";
import { requireAiConfig } from "../settings";
import {
  decideClaim,
  listPendingClaims,
  listWikiPages,
  listWikiPageVersions,
  listWikiSkills,
  saveWikiPage,
  startWikiBuild,
  type KnowledgeClaim,
  type KnowledgePage,
  type KnowledgePageVersion,
  type KnowledgeSkill,
} from "./api";

type Section = "pages" | "inbox" | "skills";

const LEVEL_LABELS = ["Aware", "Used", "Proficient", "Advanced", "Expert"];

export function KnowledgePage() {
  const [section, setSection] = useState<Section>("pages");
  const [pages, setPages] = useState<KnowledgePage[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [draftBody, setDraftBody] = useState("");
  const [changeNote, setChangeNote] = useState("");
  const [versions, setVersions] = useState<KnowledgePageVersion[]>([]);
  const [showVersions, setShowVersions] = useState(false);
  const [inbox, setInbox] = useState<KnowledgeClaim[]>([]);
  const [skills, setSkills] = useState<KnowledgeSkill[]>([]);
  const [loading, setLoading] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const [p, c, s] = await Promise.all([
        listWikiPages(),
        listPendingClaims(),
        listWikiSkills(),
      ]);
      setPages(p);
      setInbox(c);
      setSkills(s);
      if (p.length && !selectedSlug) setSelectedSlug(p[0].slug);
    } catch (err) {
      showToast(errorMessage(err, "Could not load Knowledge Wiki."), { variant: "error" });
    } finally {
      setLoading(false);
    }
  }, [selectedSlug]);

  useTabEnter("tab-knowledge", () => {
    void reload();
  });

  const activePage = pages.find((p) => p.slug === selectedSlug) || pages[0] || null;

  useEffect(() => {
    if (!activePage || !showVersions) return;
    void listWikiPageVersions(activePage.slug)
      .then(setVersions)
      .catch(() => setVersions([]));
  }, [activePage, showVersions]);

  async function handleSave() {
    if (!activePage) return;
    try {
      const updated = await saveWikiPage(
        activePage.slug,
        activePage.title,
        draftBody,
        changeNote.trim() || "Manual edit",
      );
      setPages((prev) => prev.map((p) => (p.slug === updated.slug ? updated : p)));
      setEditing(false);
      setChangeNote("");
      showToast(`Saved ${updated.title} (v${updated.version}).`, { variant: "info" });
    } catch (err) {
      showToast(errorMessage(err, "Could not save page."), { variant: "error" });
    }
  }

  async function handleDecision(claimId: string, decision: "approve" | "reject") {
    try {
      await decideClaim(claimId, decision);
      setInbox((prev) => prev.filter((c) => c.id !== claimId));
      const updatedSkills = await listWikiSkills();
      setSkills(updatedSkills);
      showToast(decision === "approve" ? "Claim approved." : "Claim rejected.", {
        variant: "info",
      });
    } catch (err) {
      showToast(errorMessage(err, "Could not update claim."), { variant: "error" });
    }
  }

  async function handleRebuild() {
    const config = requireAiConfig();
    if (!config || rebuilding) return;
    setRebuilding(true);
    try {
      const started = await startWikiBuild(config, "full");
      showToast("Started Wiki rebuild in AI Assistant.", { variant: "info" });
      emit("assistant:open-session", { sessionId: started.session_id });
    } catch (err) {
      showToast(errorMessage(err, "Could not start Wiki rebuild."), { variant: "error" });
    } finally {
      setRebuilding(false);
    }
  }

  return (
    <section className="workspace-page" aria-label="Knowledge Wiki" style={{ padding: "24px", display: "grid", gap: "16px" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
        <div>
          <h1>Knowledge Wiki</h1>
          <p className="muted-copy">
            Evidence-backed personal knowledge base powering matching, gap analysis, and cover letters.
          </p>
        </div>
        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
          <GlassButton size="sm" variant={section === "pages" ? "filled" : "glass"} onClick={() => setSection("pages")}>
            Pages ({pages.length})
          </GlassButton>
          <GlassButton size="sm" variant={section === "inbox" ? "filled" : "glass"} onClick={() => setSection("inbox")}>
            Inbox ({inbox.length})
          </GlassButton>
          <GlassButton size="sm" variant={section === "skills" ? "filled" : "glass"} onClick={() => setSection("skills")}>
            Skills ({skills.length})
          </GlassButton>
          <GlassButton size="sm" variant="filled" icon={<Icon name="sparkles" />} disabled={rebuilding} onClick={() => void handleRebuild()}>
            {rebuilding ? "Starting…" : "Rebuild Wiki"}
          </GlassButton>
        </div>
      </header>

      {loading && <p className="muted-copy">Loading Knowledge Wiki…</p>}

      {section === "pages" && (
        <div style={{ display: "grid", gridTemplateColumns: "220px 1fr", gap: "16px", alignItems: "start" }}>
          <GlassCard padding="12px" radius="18px">
            <h2 style={{ fontSize: "0.95rem", marginBottom: "8px" }}>Pages</h2>
            {!pages.length && <p className="muted-copy">No pages yet. Click Rebuild Wiki or tell the AI Assistant about your background.</p>}
            <div style={{ display: "grid", gap: "6px" }}>
              {pages.map((p) => (
                <button
                  key={p.slug}
                  type="button"
                  className={`agent-session-chip${activePage?.slug === p.slug ? " active" : ""}`}
                  onClick={() => {
                    setSelectedSlug(p.slug);
                    setEditing(false);
                    setShowVersions(false);
                  }}
                >
                  {p.title} <span className="muted-copy">v{p.version}</span>
                </button>
              ))}
            </div>
          </GlassCard>

          <GlassCard padding="18px" radius="18px">
            {activePage ? (
              <>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "12px" }}>
                  <div>
                    <h2>{activePage.title}</h2>
                    <span className="muted-copy">
                      {activePage.slug} · v{activePage.version} · {activePage.claim_ids.length} cited claims
                    </span>
                  </div>
                  <div style={{ display: "flex", gap: "8px" }}>
                    <GlassButton size="sm" onClick={() => setShowVersions((v) => !v)}>
                      {showVersions ? "Hide history" : "History"}
                    </GlassButton>
                    {!editing ? (
                      <GlassButton
                        size="sm"
                        onClick={() => {
                          setDraftBody(activePage.body_md);
                          setEditing(true);
                        }}
                      >
                        Edit
                      </GlassButton>
                    ) : (
                      <>
                        <GlassButton size="sm" variant="filled" onClick={() => void handleSave()}>
                          Save
                        </GlassButton>
                        <GlassButton size="sm" onClick={() => setEditing(false)}>
                          Cancel
                        </GlassButton>
                      </>
                    )}
                  </div>
                </div>
                {editing ? (
                  <div style={{ display: "grid", gap: "8px" }}>
                    <input
                      className="career-input"
                      placeholder="Change note (optional)"
                      value={changeNote}
                      onChange={(e) => setChangeNote(e.target.value)}
                    />
                    <textarea
                      className="career-input"
                      rows={16}
                      value={draftBody}
                      onChange={(e) => setDraftBody(e.target.value)}
                    />
                  </div>
                ) : (
                  <div
                    className="detail-description"
                    dangerouslySetInnerHTML={{ __html: renderMarkdown(activePage.body_md) }}
                  />
                )}
                {showVersions && (
                  <div style={{ marginTop: "16px", borderTop: "1px solid var(--border-subtle, #333)", paddingTop: "12px" }}>
                    <h3>Version history</h3>
                    {versions.map((v) => (
                      <div key={v.version} style={{ marginBottom: "8px" }}>
                        <strong>v{v.version}</strong> — {v.change_note || "Update"} ({new Date(v.created_at).toLocaleString()})
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <p className="muted-copy">Select a page or rebuild your Wiki to get started.</p>
            )}
          </GlassCard>
        </div>
      )}

      {section === "inbox" && (
        <GlassCard padding="18px" radius="18px">
          <h2>Pending Claims Inbox</h2>
          {!inbox.length && <p className="muted-copy">No pending claims to review.</p>}
          <div style={{ display: "grid", gap: "10px", marginTop: "10px" }}>
            {inbox.map((claim) => (
              <div key={claim.id} className="agent-approval-card">
                <div className="agent-approval-title">
                  {claim.kind} · {claim.subject_key}
                </div>
                <p>{claim.statement}</p>
                {claim.evidence && <p className="muted-copy">Evidence: “{claim.evidence}”</p>}
                <div className="agent-approval-actions">
                  <button type="button" className="glass" onClick={() => void handleDecision(claim.id, "approve")}>
                    Approve
                  </button>
                  <button type="button" className="glass" onClick={() => void handleDecision(claim.id, "reject")}>
                    Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        </GlassCard>
      )}

      {section === "skills" && (
        <GlassCard padding="18px" radius="18px">
          <h2>Skill Graph</h2>
          {!skills.length && <p className="muted-copy">No materialized skills yet.</p>}
          {skills.length > 0 && (
            <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "8px" }}>
              <thead>
                <tr style={{ textAlign: "left" }}>
                  <th>Skill</th>
                  <th>Level</th>
                  <th>Evidence</th>
                  <th>Last Used</th>
                </tr>
              </thead>
              <tbody>
                {skills.map((s) => (
                  <tr key={s.skill_key}>
                    <td>{s.display}</td>
                    <td>{LEVEL_LABELS[s.level] ?? `L${s.level}`} ({s.level}/4)</td>
                    <td>{s.evidence_count}</td>
                    <td>{s.last_used || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </GlassCard>
      )}
    </section>
  );
}
