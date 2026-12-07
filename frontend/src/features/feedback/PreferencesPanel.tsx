import { GlassButton } from "@zakisheriff/liquid-glass";
import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../shared/lib/http";
import { showToast } from "../../shared/ui/feedback";
import {
  getCareerPreferences,
  getFeedbackInsights,
  updateCareerPreferences,
  upsertFeedbackOverride,
  type CareerPreferenceItem,
  type FeedbackInsights,
} from "./api";

type PrefRow = { key: string; label: string; placeholder: string };

const PREF_ROWS: PrefRow[] = [
  { key: "target_roles", label: "Target roles", placeholder: "backend, ml, fullstack" },
  { key: "locations", label: "Target locations", placeholder: "Toronto, Waterloo, Remote" },
  { key: "work_modes", label: "Work modes", placeholder: "remote, hybrid" },
  { key: "excluded_companies", label: "Excluded companies", placeholder: "Comma-separated company names" },
];

export function PreferencesPanel() {
  const [values, setValues] = useState<Record<string, string>>({});
  const [hardFlags, setHardFlags] = useState<Record<string, boolean>>({});
  const [insights, setInsights] = useState<FeedbackInsights | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const [prefRes, insRes] = await Promise.all([
        getCareerPreferences(),
        getFeedbackInsights(),
      ]);
      const nextVals: Record<string, string> = {};
      const nextHard: Record<string, boolean> = {};
      for (const item of prefRes.items) {
        nextVals[item.key] = Array.isArray(item.value)
          ? item.value.join(", ")
          : String(item.value ?? "");
        nextHard[item.key] = Boolean(item.hard);
      }
      setValues(nextVals);
      setHardFlags(nextHard);
      setInsights(insRes);
    } catch {
      /* Optional panel load. */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function savePreferences() {
    setSaving(true);
    try {
      const items: CareerPreferenceItem[] = PREF_ROWS.map((row) => {
        const list = (values[row.key] || "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        return {
          key: row.key,
          value: list,
          hard: row.key === "excluded_companies" ? true : Boolean(hardFlags[row.key]),
        };
      });
      await updateCareerPreferences(items);
      showToast("Career preferences saved.", { variant: "info" });
    } catch (err) {
      showToast(errorMessage(err, "Could not save preferences."), { variant: "error" });
    } finally {
      setSaving(false);
    }
  }

  async function applyOverride(feature: string, value: string, action: "pin" | "ban" | "reset") {
    try {
      await upsertFeedbackOverride(feature, value, action);
      showToast(`Applied ${action} on ${feature}: ${value}.`, { variant: "info" });
      await load();
    } catch (err) {
      showToast(errorMessage(err, "Could not update override."), { variant: "error" });
    }
  }

  const flatAffinities: { feature: string; value: string; score: number }[] = [];
  if (insights) {
    for (const [feature, byVal] of Object.entries(insights.affinities)) {
      for (const [value, score] of Object.entries(byVal)) {
        flatAffinities.push({ feature, value, score });
      }
    }
  }
  const topPositive = flatAffinities
    .filter((a) => a.score > 0.05)
    .sort((a, b) => b.score - a.score)
    .slice(0, 10);
  const topNegative = flatAffinities
    .filter((a) => a.score < -0.05)
    .sort((a, b) => a.score - b.score)
    .slice(0, 10);

  return (
    <div style={{ display: "grid", gap: "16px" }}>
      <div style={{ display: "grid", gap: "10px" }}>
        <p className="muted-copy">
          Hard constraints strictly filter recommendations; soft preferences add a ranking boost.
          Explicit preferences always take precedence over learned affinities.
        </p>
        {PREF_ROWS.map((row) => (
          <div key={row.key} style={{ display: "grid", gap: "4px" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <label className="field-label" htmlFor={`pref-${row.key}`}>
                {row.label}
              </label>
              {row.key !== "excluded_companies" && (
                <label style={{ fontSize: "0.85rem", display: "flex", gap: "6px", alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={Boolean(hardFlags[row.key])}
                    onChange={(e) =>
                      setHardFlags((prev) => ({ ...prev, [row.key]: e.target.checked }))
                    }
                  />
                  Hard filter
                </label>
              )}
            </div>
            <input
              id={`pref-${row.key}`}
              className="career-input"
              placeholder={row.placeholder}
              value={values[row.key] || ""}
              onChange={(e) => setValues((prev) => ({ ...prev, [row.key]: e.target.value }))}
            />
          </div>
        ))}
        <div>
          <GlassButton size="sm" variant="filled" disabled={saving} onClick={() => void savePreferences()}>
            {saving ? "Saving…" : "Save preferences"}
          </GlassButton>
        </div>
      </div>

      {insights && (
        <div style={{ display: "grid", gap: "10px" }}>
          <h3>Learned Signals ({insights.event_count} events · model v{insights.model_version})</h3>
          {topPositive.length === 0 && topNegative.length === 0 && (
            <p className="muted-copy">Not enough interaction history yet. Browse, bookmark, or dismiss roles to train your preferences.</p>
          )}
          {[...topPositive, ...topNegative].map((item) => (
            <div
              key={`${item.feature}:${item.value}`}
              style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}
            >
              <span>
                <strong>{item.feature}</strong>: {item.value} ({item.score > 0 ? "+" : ""}
                {item.score.toFixed(2)})
              </span>
              <span style={{ display: "flex", gap: "4px" }}>
                <button type="button" className="glass" onClick={() => void applyOverride(item.feature, item.value, "pin")}>
                  Pin
                </button>
                <button type="button" className="glass" onClick={() => void applyOverride(item.feature, item.value, "ban")}>
                  Ban
                </button>
                <button type="button" className="glass" onClick={() => void applyOverride(item.feature, item.value, "reset")}>
                  Reset
                </button>
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
