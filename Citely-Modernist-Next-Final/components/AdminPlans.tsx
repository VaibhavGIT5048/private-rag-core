"use client";
// The admin console's plan screens (story 3.2, T3.2.7): the Plans screen, one workspace's plan and overrides (in the user drawer),
// and the ledger viewer. The server owns every value. Each change (a plan edit, a plan switch, an override) is ONE flow with named
// phases (lib/admin-plans.mjs: idle, editing, confirming, saving, saved, refused, failed), asks for a reason in a confirmation
// dialog, and sends once however often the button is clicked.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { AdminError, api, type AdminEnv, type Ledger, type PlanRow, type WorkspaceEntitlements } from "@/lib/admin";
import { KNOWN_KEYS, changedValues, costText, describeKey, flowTransition, formatValue, loadPhase, parseValue, showsDialog } from "@/lib/admin-plans.mjs";
import { Loading, Problem, useLoad, when, type View } from "./admin-kit";

// ---- views (keys in the shared store, environment first) ---------------------------------------------------------------

export const planView = (env: AdminEnv): View<PlanRow[]> => ({ key: `${env.id}:plans`, load: () => api.plans(env) });
const entitlementView = (env: AdminEnv, id: string): View<WorkspaceEntitlements> => ({ key: `${env.id}:entitlements:${id}`, load: () => api.workspaceEntitlements(env, id) });
type LedgerQuery = { workspace_id?: string; feature?: string; day?: string };
export const ledgerView = (env: AdminEnv, q: LedgerQuery): View<Ledger> =>
  ({ key: `${env.id}:ledger:${q.workspace_id || ""}:${q.feature || ""}:${q.day || ""}`, load: () => api.ledger(env, q) });

// ---- one change as one flow --------------------------------------------------------------------------------------------

export type FlowState = { phase: string; message?: string; errors?: Record<string, string> };
type FlowEvent = { type: string; message?: string; errors?: Record<string, string> };

/** The state of one change. `move` applies the transition at once to a ref, so two clicks in the same frame see each other's move:
 *  only the first `confirm` is allowed, and the request is sent only when `move` says it was. */
export function useChange() {
  const [state, setState] = useState<FlowState>({ phase: "idle" });
  const latest = useRef(state);
  const move = useCallback((event: FlowEvent) => {
    const next = flowTransition(latest.current, event) as FlowState;
    if (next === latest.current) return false;
    latest.current = next; setState(next);
    return true;
  }, []);
  /** Confirm, send once, and move to saved, refused or failed by what comes back. */
  const send = useCallback(async <T,>(request: () => Promise<T>, done: (result: T) => void) => {
    if (!move({ type: "confirm" })) return;
    try { done(await request()); move({ type: "ok" }); }
    catch (e) {
      const err = e as AdminError;
      if (err.status === 422 || err.status === 404 || err.status === 409) move({ type: "refuse", message: err.message, errors: err.errors ?? (err.key ? { [err.key]: err.message } : {}) });
      else move({ type: "fail", message: err.message });
    }
  }, [move]);
  return { state, move, send };
}

/** The confirmation: what will change, and (unless `setReason` is left out, when the reason was asked elsewhere) the reason that goes into
 *  the activity log. Open as a function of the flow's phase. Keyboard: Tab stays inside, Escape cancels, and focus goes back to what opened it. */
export function ChangeDialog({ title, lines, state, reason = "", setReason, minReason = 1, confirmLabel = "Confirm and save", onConfirm, onCancel }: {
  title: string; lines: string[]; state: FlowState; reason?: string; setReason?: (r: string) => void; minReason?: number; confirmLabel?: string; onConfirm: () => void; onCancel: () => void;
}) {
  const saving = state.phase === "saving", reasonError = state.errors?.reason;
  const failed = state.phase === "failed" ? state.message : state.phase === "refused" && !reasonError ? state.message : "";
  const box = useRef<HTMLDivElement>(null);
  const [opener] = useState(() => (typeof document === "undefined" ? null : document.activeElement));
  useEffect(() => () => { if (opener instanceof HTMLElement && opener.isConnected) opener.focus(); }, [opener]);
  // The button that had focus is disabled while saving, which would drop focus out of the dialog: keep it on the dialog itself.
  useEffect(() => { if (saving && !box.current?.contains(document.activeElement)) box.current?.focus(); }, [saving]);
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); if (!saving) onCancel(); return; }
    if (e.key !== "Tab") return;
    const inside = Array.from(box.current?.querySelectorAll<HTMLElement>("button, textarea, input, select") ?? []).filter((el) => !(el as HTMLButtonElement).disabled);
    if (inside.length === 0) { e.preventDefault(); return; }
    const first = inside[0], last = inside[inside.length - 1], active = document.activeElement;
    if (e.shiftKey && (active === first || !box.current?.contains(active))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (active === last || !box.current?.contains(active))) { e.preventDefault(); first.focus(); }
  };
  return (
    <div className="adm-dialog-backdrop">
      <div className="adm-dialog" ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="adm-dialog-title" onKeyDown={keys}>
        <h3 id="adm-dialog-title">{title}</h3>
        <ul className="adm-dialog-lines">{lines.map((l) => <li key={l}>{l}</li>)}</ul>
        {setReason && <label className="adm-field"><span>Reason (required; it is written to the activity log)</span>
          <textarea autoFocus rows={3} maxLength={500} value={reason} disabled={saving} aria-invalid={!!reasonError} aria-describedby={reasonError ? "adm-reason-error" : undefined}
            onChange={(e) => setReason(e.target.value)} /></label>}
        {reasonError && <p id="adm-reason-error" className="adm-error" role="alert">{reasonError}</p>}
        {failed && <p className="adm-error" role="alert">{failed}</p>}
        <div className="adm-row">
          <button type="button" className="adm-btn" autoFocus={!setReason} disabled={saving} onClick={onCancel}>Cancel</button>
          <button type="button" className="adm-btn primary" disabled={saving || (!!setReason && reason.trim().length < minReason)} onClick={onConfirm}>
            {saving ? "Saving…" : state.phase === "failed" ? "Try again" : confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}

const keyLabel = (key: string, value?: unknown) => describeKey(key, value).label;
const draftText = (value: unknown) => (Array.isArray(value) ? value.join(", ") : value === undefined || value === null ? "" : String(value));

// ---- the Plans screen --------------------------------------------------------------------------------------------------

function PlanCard({ env, plan, onSaved }: { env: AdminEnv; plan: PlanRow; onSaved: (plan: PlanRow) => void }) {
  const flow = useChange(), { state } = flow;
  const [draft, setDraft] = useState<Record<string, string>>({}), [reason, setReason] = useState("");
  const keys = [...new Set([...KNOWN_KEYS, ...Object.keys(plan.values)])];
  const editing = state.phase !== "idle" && state.phase !== "saved";
  const parsed = changedValues(plan.values, draft) as { ok: boolean; values: Record<string, unknown>; errors: Record<string, string> }, count = Object.keys(parsed.values).length;
  const startEdit = () => { setDraft({}); setReason(""); flow.move({ type: "edit" }); };
  const change = (key: string, text: string) => { setDraft((d) => ({ ...d, [key]: text })); flow.move({ type: "edit" }); };
  const lines = Object.entries(parsed.values).map(([k, v]) => `${keyLabel(k, plan.values[k])}: ${formatValue(k, plan.values[k])} → ${formatValue(k, v)}`);
  const confirm = () => flow.send(() => api.savePlan(env, plan.id, parsed.values, reason.trim()), (saved) => { onSaved(saved); setDraft({}); });
  return (
    <section className="adm-card adm-plan" aria-label={`Plan ${plan.name}`}>
      <div className="adm-row spread">
        <div className="adm-row"><h2>{plan.name}</h2>{!plan.visible && <span className="adm-status s-pending"><i aria-hidden="true" />hidden</span>}</div>
        {!editing && <button className="adm-btn small" onClick={startEdit}>Edit {plan.name}</button>}
      </div>
      {state.phase === "saved" && <p className="adm-note" role="status">Saved. {plan.name} applies from the next request.</p>}
      {!editing ? (
        <dl className="adm-facts">{keys.map((k) => <Fact key={k} label={keyLabel(k, plan.values[k])} value={formatValue(k, plan.values[k])} />)}</dl>
      ) : (
        <div className="adm-stack">
          <div className="adm-form-grid">
            {keys.map((k) => {
              const { kind, label } = describeKey(k, plan.values[k]), id = `plan-${plan.id}-${k}`;
              const serverError = state.phase === "refused" ? state.errors?.[k] : undefined, error = parsed.errors[k] ?? serverError;
              return (
                <div className="adm-field" key={k}>
                  <label htmlFor={id}>{label}</label>
                  <input id={id} inputMode={kind === "int" ? "numeric" : "text"} value={draft[k] ?? draftText(plan.values[k])} placeholder={plan.values[k] === undefined ? "Default" : ""}
                    aria-invalid={!!error} aria-describedby={error ? id + "-error" : undefined} onChange={(e) => change(k, e.target.value)} />
                  <small className="adm-muted">{kind === "list" ? "Names, separated by commas." : plan.values[k] >= 1_000_000_000 ? "No limit today." : " "}</small>
                  {error && <small id={id + "-error"} className="adm-error" role="alert">{error}</small>}
                </div>
              );
            })}
          </div>
          {state.phase === "refused" && state.message && !showsDialog(state) && Object.keys(state.errors ?? {}).length === 0 && <p className="adm-error" role="alert">{state.message}</p>}
          <div className="adm-row">
            <button className="adm-btn primary" disabled={!parsed.ok || count === 0} onClick={() => flow.move({ type: "review" })}>{count === 0 ? "Review changes" : `Review ${count} ${count === 1 ? "change" : "changes"}`}</button>
            <button className="adm-link" onClick={() => flow.move({ type: "reset" })}>Cancel</button>
          </div>
        </div>
      )}
      {showsDialog(state) && <ChangeDialog title={`Change the ${plan.name} plan`} lines={lines} state={state} reason={reason} setReason={setReason}
        onConfirm={confirm} onCancel={() => flow.move({ type: "cancel" })} />}
    </section>
  );
}

function Fact({ label, value }: { label: string; value: ReactNode }) {
  return <><dt>{label}</dt><dd>{value}</dd></>;
}

export function Plans({ env, planId, footer }: { env: AdminEnv; planId?: string; footer?: (plan: PlanRow) => ReactNode }) {
  const { data, error, reload, setData } = useLoad(planView(env), [env.id]);
  const displayed = data?.filter((plan) => !planId || plan.id === planId) ?? null;
  const phase = loadPhase({ data: displayed, error }, (rows: PlanRow[]) => rows.length === 0);
  if (phase === "error") return <Problem error={error} retry={reload} />;
  if (phase === "loading") return <Loading />;
  if (phase === "empty") return <p className="adm-empty">No plans are set up on this server yet.</p>;
  return (
    <div className={planId ? "adm-stack adm-limits" : "adm-stack"}>
      <p className="adm-muted">What each plan allows. A change applies from the next request and is written to the activity log with your reason. Credits are points: 100 is one average question.</p>
      {displayed!.map((p) => <PlanCard key={p.id} env={env} plan={p} onSaved={(saved) => setData(data!.map((x) => (x.id === saved.id ? saved : x)))} />)}
      {footer?.(displayed![0])}
    </div>
  );
}

// ---- one workspace: its plan and its overrides (in the user drawer) ------------------------------------------------------

type OverrideDraft = { key: string; kind: "set" | "clear"; text: string };

export function WorkspacePlan({ env, workspaceId, isAdmin = false }: { env: AdminEnv; workspaceId: string; isAdmin?: boolean }) {
  const entitlements = useLoad(entitlementView(env, workspaceId), [env.id, workspaceId]);
  const plans = useLoad(planView(env), [env.id]);
  const planFlow = useChange(), overrideFlow = useChange();
  const [planChoice, setPlanChoice] = useState<string | null>(null), [planReason, setPlanReason] = useState("");
  const [draft, setDraft] = useState<OverrideDraft | null>(null), [overrideReason, setOverrideReason] = useState("");
  const phase = loadPhase({ data: entitlements.data, error: entitlements.error }, () => false);
  if (phase === "error") return <Problem error={entitlements.error} retry={entitlements.reload} />;
  if (phase === "loading") return <Loading />;
  const data = entitlements.data!, planList = plans.data ?? [];
  const choice = planChoice ?? data.plan ?? "", options = planList.filter((p) => p.visible || p.id === data.plan || isAdmin);   // the hidden Internal plan is for admin accounts
  const planName = (id: string | null) => planList.find((p) => p.id === id)?.name ?? id ?? "none";
  const keys = Object.keys(data.effective).sort((a, b) => KNOWN_KEYS.indexOf(a) - KNOWN_KEYS.indexOf(b));

  const confirmPlan = () => planFlow.send(() => api.setWorkspacePlan(env, workspaceId, choice, planReason.trim()), (r) => { entitlements.setData(r); setPlanChoice(null); });
  const open = (key: string, kind: "set" | "clear") => { setDraft({ key, kind, text: draftText(data.overrides[key]?.value ?? data.effective[key]) }); setOverrideReason(""); overrideFlow.move({ type: "edit" }); if (kind === "clear") overrideFlow.move({ type: "review" }); };
  const parsedOverride = draft && draft.kind === "set" ? parseValue(describeKey(draft.key, data.effective[draft.key]).kind, draft.text) : null;
  const overrideLines = !draft ? [] : draft.kind === "clear"
    ? [`${keyLabel(draft.key)}: remove the override (${formatValue(draft.key, data.overrides[draft.key]?.value)}); the plan's value ${formatValue(draft.key, planList.find((p) => p.id === data.plan)?.values[draft.key])} applies again`]
    : [`${keyLabel(draft.key)}: ${formatValue(draft.key, data.effective[draft.key])} → ${parsedOverride?.ok ? formatValue(draft.key, parsedOverride.value) : draft.text}`];
  const confirmOverride = () => {
    if (!draft) return;
    const reason = overrideReason.trim();
    void overrideFlow.send(() => (draft.kind === "clear" ? api.clearOverride(env, workspaceId, draft.key, reason)
      : api.setOverride(env, workspaceId, draft.key, (parsedOverride as { value: unknown }).value, reason)), (r) => { entitlements.setData(r); setDraft(null); });
  };
  const closeOverride = () => { overrideFlow.move({ type: "cancel" }); if (draft?.kind === "clear") { overrideFlow.move({ type: "reset" }); setDraft(null); } };
  const stopOverride = () => { overrideFlow.move({ type: "reset" }); setDraft(null); };
  const fieldError = overrideFlow.state.phase === "refused" && draft ? overrideFlow.state.errors?.[draft.key] : undefined;

  return (
    <div className="adm-stack adm-entitlements">
      <div className="adm-row">
        <label className="adm-field adm-inline"><span>Plan</span>
          <select value={choice} disabled={planFlow.state.phase === "saving"} onChange={(e) => { setPlanChoice(e.target.value); planFlow.move({ type: "edit" }); }}>
            {options.length === 0 && <option value={choice}>{planName(data.plan)}</option>}
            {options.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select></label>
        <button className="adm-btn" disabled={choice === (data.plan ?? "") || !choice} onClick={() => { setPlanReason(""); planFlow.move({ type: "edit" }); planFlow.move({ type: "review" }); }}>Change plan</button>
      </div>
      {planFlow.state.phase === "saved" && <p className="adm-note" role="status">Plan changed. It applies from the next request.</p>}
      {overrideFlow.state.phase === "saved" && <p className="adm-note" role="status">Saved. It applies from the next request.</p>}
      <table className="adm-table compact" aria-label="Effective limits">
        <thead><tr><th>Setting</th><th>Now</th><th>From</th><th /></tr></thead>
        <tbody>
          {keys.map((k) => {
            const o = data.overrides[k];
            return (
              <tr key={k}>
                <td>{keyLabel(k, data.effective[k])}</td>
                <td>{formatValue(k, data.effective[k])}</td>
                <td>{o ? <span className="adm-status s-suspended" title={`${o.reason} — ${o.set_by}, ${when(o.set_at)}`}><i aria-hidden="true" />override</span> : <span className="adm-muted">plan</span>}</td>
                <td className="num"><button className="adm-link" onClick={() => open(k, "set")} aria-label={`Set override for ${keyLabel(k, data.effective[k])}`}>Set override</button>
                  {o && <button className="adm-link" onClick={() => open(k, "clear")} aria-label={`Clear override for ${keyLabel(k, data.effective[k])}`}>Clear</button>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {draft?.kind === "set" && (
        <form className="adm-card" aria-label={`Override ${keyLabel(draft.key)}`} onSubmit={(e) => { e.preventDefault(); if (parsedOverride?.ok) overrideFlow.move({ type: "review" }); }}>
          <label className="adm-field"><span>{keyLabel(draft.key)} for this workspace only</span>
            <input value={draft.text} aria-invalid={!!fieldError || parsedOverride?.ok === false} onChange={(e) => { setDraft({ ...draft, text: e.target.value }); overrideFlow.move({ type: "edit" }); }} /></label>
          {parsedOverride?.ok === false && <small className="adm-error" role="alert">{parsedOverride.error}</small>}
          {fieldError && <small className="adm-error" role="alert">{fieldError}</small>}
          <div className="adm-row"><button className="adm-btn primary" disabled={!parsedOverride?.ok}>Review override</button><button type="button" className="adm-link" onClick={stopOverride}>Cancel</button></div>
        </form>
      )}
      {planFlow.state.phase === "refused" && !showsDialog(planFlow.state) && <p className="adm-error" role="alert">{planFlow.state.message}</p>}
      {showsDialog(planFlow.state) && <ChangeDialog title="Change this workspace's plan" lines={[`${planName(data.plan)} → ${planName(choice)}`]} state={planFlow.state}
        reason={planReason} setReason={setPlanReason} onConfirm={confirmPlan} onCancel={() => planFlow.move({ type: "cancel" })} />}
      {draft && showsDialog(overrideFlow.state) && <ChangeDialog title={draft.kind === "clear" ? "Clear this override" : "Set this override"} lines={overrideLines} state={overrideFlow.state}
        reason={overrideReason} setReason={setOverrideReason} onConfirm={confirmOverride} onCancel={closeOverride} />}
      {draft?.kind === "clear" && overrideFlow.state.phase === "refused" && !showsDialog(overrideFlow.state) && <p className="adm-error" role="alert">{overrideFlow.state.message}</p>}
    </div>
  );
}

// ---- the ledger viewer -------------------------------------------------------------------------------------------------

const FEATURES: [string, string][] = [["", "Every feature"], ["question", "Questions"], ["rewrite", "Rewrites"], ["repair", "Repairs"], ["embedding", "Embeddings"], ["upload", "Uploads"],
  ["ocr_image", "Picture text"], ["categorize", "Auto-tagging"], ["diagram", "Diagrams"], ["system", "System"], ["adjustment", "Adjustments"]];
const featureName = (f: string) => FEATURES.find(([id]) => id === f)?.[1] ?? f;
const num = (n: number) => n.toLocaleString("en-US");

/** What was spent (settled entries only), per day and feature, with today's and this month's totals. Sums only: never a document's text or name. */
export function LedgerViewer({ env, workspaceId }: { env: AdminEnv; workspaceId?: string }) {
  const [form, setForm] = useState({ workspace: "", feature: "", day: "" }), [applied, setApplied] = useState({ workspace: "", feature: "", day: "" });
  const query: LedgerQuery = { workspace_id: workspaceId ?? (applied.workspace.trim() || undefined), feature: applied.feature || undefined, day: applied.day || undefined };
  const { data, error, busy, reload } = useLoad(ledgerView(env, query), [env.id, query.workspace_id, query.feature, query.day]);
  const phase = loadPhase({ data, error }, (d: Ledger) => d.rows.length === 0);
  return (
    <div className="adm-stack adm-ledger">
      <form className="adm-row adm-filters" aria-label="Ledger filters" onSubmit={(e) => { e.preventDefault(); setApplied(form); }}>
        {workspaceId === undefined && <label className="adm-field"><span>Workspace id</span>
          <input value={form.workspace} placeholder="Every workspace" onChange={(e) => setForm({ ...form, workspace: e.target.value })} /></label>}
        <label className="adm-field"><span>Feature</span>
          <select value={form.feature} onChange={(e) => setForm({ ...form, feature: e.target.value })}>{FEATURES.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
        <label className="adm-field"><span>Day</span><input type="date" value={form.day} onChange={(e) => setForm({ ...form, day: e.target.value })} /></label>
        <button className="adm-btn primary" disabled={busy}>Show</button>
      </form>
      {phase === "error" && <Problem error={error} retry={reload} />}
      {phase === "loading" && <Loading />}
      {(phase === "ready" || phase === "empty") && (<>
        <div className="adm-tiles">
          <div className="adm-tile"><span className="adm-label">Today</span><strong>{num(data!.today.credits)}</strong><small>credits · est. {costText(data!.today.estimated_micro_usd)}</small></div>
          <div className="adm-tile"><span className="adm-label">This month</span><strong>{num(data!.month.credits)}</strong><small>credits · est. {costText(data!.month.estimated_micro_usd)}</small></div>
        </div>
        {phase === "empty" ? <p className="adm-empty">Nothing was spent for these filters.</p> : (
          <div className="adm-table-wrap" aria-busy={busy}>
            <table className="adm-table">
              <thead><tr><th>Day</th><th>Feature</th><th className="num">Entries</th><th className="num">Credits</th><th className="num">Tokens in</th><th className="num">Tokens out</th><th className="num">Est. cost</th></tr></thead>
              <tbody>{data!.rows.map((r) => (
                <tr key={r.day + r.feature}><td>{r.day}</td><td>{featureName(r.feature)}</td><td className="num">{num(r.entries)}</td><td className="num">{num(r.credits)}</td>
                  <td className="num">{num(r.input_tokens)}</td><td className="num">{num(r.output_tokens)}</td><td className="num">{costText(r.estimated_micro_usd)}</td></tr>))}</tbody>
            </table>
          </div>
        )}
        <p className="adm-fine">Only settled spend is counted. The cost is an estimate from the model rates; it is never shown to users.</p>
      </>)}
    </div>
  );
}
