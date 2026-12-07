import { GlassButton, GlassCard } from "@zakisheriff/liquid-glass";
import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../shared/lib/http";
import { emit } from "../../shared/events";
import { useTabEnter } from "../../shared/lib/navigation";
import { showToast } from "../../shared/ui/feedback";
import { Icon } from "../../shared/ui/Icon";
import { requireAiConfig } from "../settings";
import {
  getGrowthPlan,
  getTodayTasks,
  listGapReports,
  listGrowthPlans,
  patchPlanTask,
  startGrowthWorkflow,
  type GapReport,
  type GrowthPlan,
  type GrowthPlanDetail,
  type PlanCheckin,
  type PlanTask,
} from "./api";

type Section = "today" | "plans" | "reports";

export function GrowthPage() {
  const [section, setSection] = useState<Section>("today");
  const [todayTasks, setTodayTasks] = useState<PlanTask[]>([]);
  const [dueCheckins, setDueCheckins] = useState<PlanCheckin[]>([]);
  const [plans, setPlans] = useState<GrowthPlan[]>([]);
  const [activePlan, setActivePlan] = useState<GrowthPlanDetail | null>(null);
  const [reports, setReports] = useState<GapReport[]>([]);
  const [roleInput, setRoleInput] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const [todayRes, planList, reportList] = await Promise.all([
        getTodayTasks(),
        listGrowthPlans(),
        listGapReports(),
      ]);
      setTodayTasks(todayRes.tasks);
      setDueCheckins(todayRes.due_checkins);
      setPlans(planList);
      setReports(reportList);
      if (planList.length) {
        const detail = await getGrowthPlan(planList[0].id);
        setActivePlan(detail);
      } else {
        setActivePlan(null);
      }
    } catch (err) {
      showToast(errorMessage(err, "Could not load Growth data."), { variant: "error" });
    } finally {
      setLoading(false);
    }
  }, []);

  useTabEnter("tab-growth", () => {
    void reload();
  });

  useEffect(() => {
    void reload();
  }, [reload]);

  async function toggleTask(task: PlanTask) {
    const nextStatus: PlanTask["status"] = task.status === "done" ? "todo" : "done";
    const note = notes[task.id] ?? task.note;
    try {
      const updated = await patchPlanTask(task.id, { status: nextStatus, note });
      setTodayTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setActivePlan((prev) =>
        prev ? { ...prev, tasks: prev.tasks.map((t) => (t.id === updated.id ? updated : t)) } : null,
      );
      if (nextStatus === "done" && note.trim()) {
        showToast("Task completed — skill evidence added to Knowledge Wiki inbox.", {
          variant: "info",
        });
      }
    } catch (err) {
      showToast(errorMessage(err, "Could not update task."), { variant: "error" });
    }
  }

  async function handleStartGap() {
    const config = requireAiConfig();
    if (!config) return;
    try {
      const started = await startGrowthWorkflow("gap_plan", config, {
        role_family: roleInput.trim() || "software engineer intern",
      });
      showToast("Started Gap Analysis & Growth Plan in AI Assistant.", { variant: "info" });
      emit("assistant:open-session", { sessionId: started.session_id });
    } catch (err) {
      showToast(errorMessage(err, "Could not start gap analysis."), { variant: "error" });
    }
  }

  async function handleStartCheckin(checkin: PlanCheckin) {
    const config = requireAiConfig();
    if (!config) return;
    try {
      const started = await startGrowthWorkflow("plan_checkin", config, {
        plan_id: checkin.plan_id,
        checkin_id: checkin.id,
        week_index: checkin.week_index,
      });
      showToast("Started Weekly Check-in in AI Assistant.", { variant: "info" });
      emit("assistant:open-session", { sessionId: started.session_id });
    } catch (err) {
      showToast(errorMessage(err, "Could not start check-in."), { variant: "error" });
    }
  }

  const weeks = new Map<number, PlanTask[]>();
  for (const task of activePlan?.tasks || []) {
    const list = weeks.get(task.week_index) || [];
    list.push(task);
    weeks.set(task.week_index, list);
  }

  return (
    <section className="workspace-page" aria-label="Growth Plan" style={{ padding: "24px", display: "grid", gap: "16px" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
        <div>
          <h1>Growth &amp; Gap Analysis</h1>
          <p className="muted-copy">
            Quantify skill gaps against target roles and execute a structured weekly plan.
          </p>
        </div>
        <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
          <GlassButton size="sm" variant={section === "today" ? "filled" : "glass"} onClick={() => setSection("today")}>
            Today ({todayTasks.length})
          </GlassButton>
          <GlassButton size="sm" variant={section === "plans" ? "filled" : "glass"} onClick={() => setSection("plans")}>
            Plans ({plans.length})
          </GlassButton>
          <GlassButton size="sm" variant={section === "reports" ? "filled" : "glass"} onClick={() => setSection("reports")}>
            Gap Reports ({reports.length})
          </GlassButton>
        </div>
      </header>

      <GlassCard padding="14px" radius="18px">
        <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
          <input
            className="career-input"
            style={{ flex: 1, minWidth: "220px" }}
            placeholder="Target role family (e.g. backend intern, ml engineer)…"
            value={roleInput}
            onChange={(e) => setRoleInput(e.target.value)}
          />
          <GlassButton size="sm" variant="filled" icon={<Icon name="target" />} onClick={() => void handleStartGap()}>
            Analyze Gap &amp; Build Plan
          </GlassButton>
        </div>
      </GlassCard>

      {dueCheckins.length > 0 && (
        <GlassCard padding="14px" radius="18px">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "12px" }}>
            <span>
              <strong>Weekly check-in due:</strong> Week {dueCheckins[0].week_index} review is ready.
            </span>
            <GlassButton size="sm" variant="filled" onClick={() => void handleStartCheckin(dueCheckins[0])}>
              Start Check-in
            </GlassButton>
          </div>
        </GlassCard>
      )}

      {loading && <p className="muted-copy">Loading growth workspace…</p>}

      {section === "today" && (
        <GlassCard padding="18px" radius="18px">
          <h2>Today&apos;s Focus</h2>
          {!todayTasks.length && <p className="muted-copy">No pending tasks for today. Run a gap analysis to generate a plan.</p>}
          <div style={{ display: "grid", gap: "10px", marginTop: "10px" }}>
            {todayTasks.map((task) => (
              <div key={task.id} className="agent-approval-card">
                <label style={{ display: "flex", gap: "8px", alignItems: "center", fontWeight: 600 }}>
                  <input
                    type="checkbox"
                    checked={task.status === "done"}
                    onChange={() => void toggleTask(task)}
                  />
                  <span>{task.title}</span>
                  <span className="muted-copy">({task.est_hours}h · Week {task.week_index})</span>
                </label>
                {task.deliverable && <p className="muted-copy">Deliverable: {task.deliverable}</p>}
                <input
                  className="career-input"
                  placeholder="Optional completion note (adds skill evidence to Wiki inbox)…"
                  value={notes[task.id] ?? task.note}
                  onChange={(e) => setNotes((prev) => ({ ...prev, [task.id]: e.target.value }))}
                />
              </div>
            ))}
          </div>
        </GlassCard>
      )}

      {section === "plans" && (
        <GlassCard padding="18px" radius="18px">
          <h2>{activePlan ? activePlan.title : "Growth Plans"}</h2>
          {!activePlan && <p className="muted-copy">No growth plans yet.</p>}
          {activePlan && (
            <>
              <p className="muted-copy">
                {activePlan.hours_per_week}h/week · {activePlan.start_date} → {activePlan.end_date} · {activePlan.status}
              </p>
              <div style={{ display: "grid", gap: "12px", marginTop: "12px" }}>
                {[...weeks.entries()].sort((a, b) => a[0] - b[0]).map(([weekIdx, wtasks]) => (
                  <details key={weekIdx} open={weekIdx === 1}>
                    <summary style={{ cursor: "pointer", fontWeight: 600 }}>
                      Week {weekIdx} ({wtasks.filter((t) => t.status === "done").length}/{wtasks.length} done)
                    </summary>
                    <div style={{ display: "grid", gap: "8px", marginTop: "8px" }}>
                      {wtasks.map((task) => (
                        <div key={task.id} className="agent-preview-row">
                          <label style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                            <input
                              type="checkbox"
                              checked={task.status === "done"}
                              onChange={() => void toggleTask(task)}
                            />
                            <span>
                              <strong>{task.title}</strong> ({task.est_hours}h)
                              {task.deliverable ? ` — ${task.deliverable}` : ""}
                            </span>
                          </label>
                        </div>
                      ))}
                    </div>
                  </details>
                ))}
              </div>
            </>
          )}
        </GlassCard>
      )}

      {section === "reports" && (
        <div style={{ display: "grid", gap: "12px" }}>
          {!reports.length && <GlassCard padding="18px" radius="18px"><p className="muted-copy">No gap reports yet.</p></GlassCard>}
          {reports.map((report) => (
            <GlassCard key={report.id} padding="18px" radius="18px">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h2>
                  {report.target_kind === "role_family"
                    ? String(report.target.role_family || "Role Family")
                    : `Target (${report.job_refs.length || 1} job)`}
                </h2>
                <span className="agent-job-score">{report.readiness}% ready</span>
              </div>
              <p className="muted-copy">
                Based on {report.job_refs.length || 1} posting(s) · {new Date(report.created_at).toLocaleDateString()}
              </p>
              <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "8px" }}>
                <thead>
                  <tr style={{ textAlign: "left" }}>
                    <th>Skill</th>
                    <th>Current</th>
                    <th>Target</th>
                    <th>Severity</th>
                    <th>Why</th>
                  </tr>
                </thead>
                <tbody>
                  {report.gaps.slice(0, 12).map((g) => (
                    <tr key={g.skill_key}>
                      <td>{g.display}</td>
                      <td>L{g.current_level}</td>
                      <td>L{g.target_level}</td>
                      <td>{g.severity.toFixed(2)}</td>
                      <td>{g.why_important || (g.blocker_status ? `Blocker: ${g.blocker_status}` : "—")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </GlassCard>
          ))}
        </div>
      )}
    </section>
  );
}
