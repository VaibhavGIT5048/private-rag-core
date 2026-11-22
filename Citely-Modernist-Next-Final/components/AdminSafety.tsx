"use client";
// The admin console's Safety screen (story 3.3): the budget state (read-only), the kill switches that are on, and when each key was last rotated.
// The server owns every value and answers each change with the whole new view, which is what this screen shows. Each change (add a switch,
// switch one back on, record a rotation) is its own flow (useChange, phases in lib/admin-plans.mjs), so one form sending never holds another,
// and each carries one operation id that a retry of the same submission reuses (a changed field makes a new one).

import { useRef, useState } from "react";
import { api, type AdminEnv, type Safety as SafetyData, type SafetySwitch } from "@/lib/admin";
import { loadPhase } from "@/lib/admin-plans.mjs";
import { ageText, budgetView, checkRotation, checkSwitchForm, dayText, localToday, needsAttention, resumesText, reverseBody, scopeText, stopsText, switchBody } from "@/lib/admin-safety.mjs";
import { ChangeDialog, useChange } from "./AdminPlans";
import { Loading, Problem, useLoad, when, type View } from "./admin-kit";

export const safetyView = (env: AdminEnv): View<SafetyData> => ({ key: `${env.id}:safety`, load: () => api.safety(env) });

const newId = () => crypto.randomUUID();
const dialogOpen = (phase: string) => phase === "confirming" || phase === "saving" || phase === "failed";

// ---- the screen --------------------------------------------------------------------------------------------------------

export function Safety({ env }: { env: AdminEnv }) {
  const { data, error, reload, setData } = useLoad(safetyView(env), [env.id]);
  const phase = loadPhase({ data, error }, () => false);
  if (phase === "error") return <Problem error={error} retry={reload} />;
  if (phase === "loading") return <Loading />;
  return (
    <div className="adm-stack">
      <BudgetCard budget={data!.budget} />
      <SwitchesCard env={env} data={data!} onData={setData} />
      <KeysCard env={env} data={data!} onData={setData} />
    </div>
  );
}

/** Overview's calm banner: shown only when the budget is not open or a switch is on. A failed request shows nothing here. */
export function SafetyBanner({ env, onOpen }: { env: AdminEnv; onOpen: () => void }) {
  const { data } = useLoad(safetyView(env), [env.id]);
  const text = needsAttention(data);
  if (!text) return null;
  return (
    <section className="adm-banner calm" aria-label="Safety notice">
      <p><strong>{text}</strong></p>
      <button className="adm-btn small" onClick={onOpen}>Open Safety</button>
    </section>
  );
}

// ---- budget (read-only) ------------------------------------------------------------------------------------------------

function BudgetCard({ budget }: { budget: SafetyData["budget"] }) {
  const view = budgetView(budget);
  return (
    <section className="adm-card adm-stack" aria-label="Budget">
      <div className="adm-row spread">
        <span className="adm-label">BUDGET</span>
        {view.pill && <span className={`adm-status s-${view.tone}`}><i aria-hidden="true" />{view.pill}</span>}
      </div>
      <p>{view.sentence}</p>
      {budget.configured && budget.since && <p className="adm-muted">Since {when(budget.since)}.</p>}
      {view.meters.length > 0 && (<>
        <div className="adm-meters">
          {view.meters.map((m: any) => (
            <div className="adm-meter-row" key={m.name}>
              <span>{m.name}</span>
              <div className="adm-meter" role="meter" aria-label={`${m.name}: ${m.text} of the cap`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={m.width} aria-valuetext={`${m.text} of the ${m.cap} cap`}>
                <i className={m.width >= m.pause ? "pause" : m.width >= m.warn ? "warn" : undefined} style={{ width: `${m.width}%` }} />
                <b aria-hidden="true" style={{ left: `${m.warn}%` }} /><b aria-hidden="true" style={{ left: `${m.pause}%` }} />
              </div>
              <strong>{m.text}</strong>
            </div>))}
        </div>
        <p className="adm-fine">Warning at {budget.warning_percent}% · free usage pauses at {budget.pause_percent}% of the daily or monthly cap, whichever is higher.</p>
      </>)}
      <p className="adm-muted">The state moves by itself as spending rises and falls; it cannot be set here. The cap is changed in the server settings.</p>
    </section>
  );
}

// ---- kill switches -----------------------------------------------------------------------------------------------------

type SwitchForm = { kind: string; target: string; reason: string };
const SCOPES: [string, string][] = [["all_free", "All free usage"], ["plan", "A plan"], ["feature", "A feature"], ["user", "One person"]];

function SwitchesCard({ env, data, onData }: { env: AdminEnv; data: SafetyData; onData: (d: SafetyData) => void }) {
  const add = useChange(), back = useChange();
  const [form, setForm] = useState<SwitchForm>({ kind: "all_free", target: "", reason: "" }), [attempted, setAttempted] = useState(false);
  const [target, setTarget] = useState<SafetySwitch | null>(null), [backReason, setBackReason] = useState("");
  const [notice, setNotice] = useState("");
  const addOp = useRef(newId()), backOp = useRef(newId());
  const saving = add.state.phase === "saving";

  const labelFor = (f: SwitchForm) => f.kind === "plan" ? data.plans.find((p) => p.id === f.target)?.label ?? f.target
    : f.kind === "feature" ? data.features.find((x) => x.id === f.target)?.label ?? f.target : f.kind === "user" ? f.target.trim().toLowerCase() : "Free";
  const picked = { scope_kind: form.kind, label: labelFor(form) };
  const edit = (patch: Partial<SwitchForm>) => { setForm((f) => ({ ...f, ...patch })); setAttempted(false); addOp.current = newId(); add.move({ type: "edit" }); };
  const checks = checkSwitchForm(form) as Record<string, string>;

  const submit = () => {
    if (Object.keys(checks).length > 0) { setAttempted(true); return; }
    setNotice(""); add.move({ type: "edit" }); add.move({ type: "review" });
  };
  const confirmAdd = () => add.send(() => api.setSwitch(env, switchBody(form, true, addOp.current)), (r) => {
    onData(r); setNotice(`Switched off: ${scopeText(picked)}.`); setForm({ kind: form.kind, target: "", reason: "" }); addOp.current = newId();
  });

  const askBack = (sw: SafetySwitch) => { setTarget(sw); setBackReason(""); backOp.current = newId(); setNotice(""); back.move({ type: "edit" }); back.move({ type: "review" }); };
  const confirmBack = () => {
    if (!target) return;
    void back.send(() => api.setSwitch(env, reverseBody(target, backReason, backOp.current)), (r) => { onData(r); setNotice(`Switched back on: ${scopeText(target)}.`); setTarget(null); backOp.current = newId(); });
  };
  const closeBack = () => { back.move({ type: "cancel" }); back.move({ type: "reset" }); setTarget(null); };

  // What the server refused, at the field it is about: a reason at the reason, an unknown person at the email, anything else for the whole form.
  const refused = add.state.phase === "refused", errs = refused ? add.state.errors ?? {} : {};
  const reasonError = (attempted && checks.reason) || errs.reason;
  const targetError = (attempted && checks.target) || errs.email || errs.scope_id || (refused && form.kind === "user" && !errs.reason ? add.state.message : "");
  const formError = refused && !reasonError && !targetError ? add.state.message : "";

  return (
    <section className="adm-card adm-stack" aria-label="Kill switches">
      <span className="adm-label">KILL SWITCHES</span>
      <p className="adm-muted">A switch stops anything that costs money for the people it names: questions, uploads, picture text and the like. They can still sign in and read their documents. Every change is written to the activity log with your reason.</p>
      {notice && <p className="adm-note" role="status">{notice}</p>}
      {data.switches.length === 0 ? <p className="adm-empty">No switches are on.</p> : (
        <ul className="adm-list" aria-label="Switches that are on">
          {data.switches.map((sw) => (
            <li key={`${sw.scope_kind}:${sw.scope_id}`}>
              <span><strong>{scopeText(sw)}</strong><br /><small className="adm-muted">{sw.reason} · {sw.changed_by} · {when(sw.changed_at)}</small></span>
              <button className="adm-btn small" aria-label={`Switch back on: ${scopeText(sw)}`} onClick={() => askBack(sw)}>Switch back on</button>
            </li>))}
        </ul>
      )}
      {back.state.phase === "refused" && !back.state.errors?.reason && <p className="adm-error" role="alert">{back.state.message}</p>}

      <form className="adm-stack adm-sub-form" aria-label="Add a switch" noValidate onSubmit={(e) => { e.preventDefault(); if (!saving) submit(); }}>
        <span className="adm-label">SWITCH SOMETHING OFF</span>
        <div className="adm-form-grid">
          <div className="adm-field">
            <label htmlFor="safety-scope">What to switch off</label>
            <select id="safety-scope" value={form.kind} disabled={saving} onChange={(e) => edit({ kind: e.target.value, target: "" })}>{SCOPES.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>
          </div>
          {form.kind === "plan" && <TargetSelect label="Plan" options={data.plans} value={form.target} disabled={saving} error={targetError} onChange={(v) => edit({ target: v })} />}
          {form.kind === "feature" && <TargetSelect label="Feature" options={data.features} value={form.target} disabled={saving} error={targetError} onChange={(v) => edit({ target: v })} />}
          {form.kind === "user" && (
            <div className="adm-field">
              <label htmlFor="safety-person">Person's email</label>
              <input id="safety-person" type="email" autoComplete="off" value={form.target} disabled={saving} aria-invalid={!!targetError} aria-describedby={targetError ? "safety-person-error" : undefined}
                onChange={(e) => edit({ target: e.target.value })} />
              {targetError && <small id="safety-person-error" className="adm-error" role="alert">{targetError}</small>}
            </div>)}
        </div>
        <div className="adm-field">
          <label htmlFor="safety-reason">Reason (required, 3 to 300 characters; it is written to the activity log)</label>
          <textarea id="safety-reason" rows={2} maxLength={300} value={form.reason} disabled={saving} aria-invalid={!!reasonError} aria-describedby={reasonError ? "safety-reason-error" : undefined}
            onChange={(e) => edit({ reason: e.target.value })} />
          {reasonError && <small id="safety-reason-error" className="adm-error" role="alert">{reasonError}</small>}
        </div>
        {formError && <p className="adm-error" role="alert">{formError}</p>}
        <div className="adm-row"><button className="adm-btn danger" disabled={saving}>Switch off</button></div>
      </form>

      {dialogOpen(add.state.phase) && <ChangeDialog title={`Switch off: ${scopeText(picked)}`} lines={[stopsText(picked), `Reason: ${form.reason.trim()}`]} state={add.state}
        confirmLabel="Switch off" onConfirm={confirmAdd} onCancel={() => add.move({ type: "cancel" })} />}
      {target && (back.state.phase === "confirming" || back.state.phase === "saving" || back.state.phase === "failed" || (back.state.phase === "refused" && !!back.state.errors?.reason)) && (
        <ChangeDialog title={`Switch back on: ${scopeText(target)}`} lines={[resumesText(target)]} state={back.state} reason={backReason} setReason={setBackReason} minReason={3}
          confirmLabel="Switch back on" onConfirm={confirmBack} onCancel={closeBack} />)}
    </section>
  );
}

function TargetSelect({ label, options, value, disabled, error, onChange }: {
  label: string; options: { id: string; label: string }[]; value: string; disabled: boolean; error?: string; onChange: (v: string) => void;
}) {
  const id = `safety-${label.toLowerCase()}`;
  return (
    <div className="adm-field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} disabled={disabled} aria-invalid={!!error} aria-describedby={error ? id + "-error" : undefined} onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose…</option>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
      </select>
      {error && <small id={id + "-error"} className="adm-error" role="alert">{error}</small>}
    </div>
  );
}

// ---- keys --------------------------------------------------------------------------------------------------------------

function KeysCard({ env, data, onData }: { env: AdminEnv; data: SafetyData; onData: (d: SafetyData) => void }) {
  const flow = useChange();
  const [form, setForm] = useState({ name: "", date: "", reason: "" }), [attempted, setAttempted] = useState(false), [notice, setNotice] = useState("");
  const op = useRef(newId());
  const name = form.name || data.keys[0]?.name || "", saving = flow.state.phase === "saving";
  const today = localToday(), checks = checkRotation({ ...form, name }, today) as Record<string, string>;
  const edit = (patch: Partial<typeof form>) => { setForm((f) => ({ ...f, ...patch })); setAttempted(false); op.current = newId(); flow.move({ type: "edit" }); };

  const submit = () => {
    if (saving) return;
    if (Object.keys(checks).length > 0) { setAttempted(true); return; }
    const key = data.keys.find((k) => k.name === name), rotated = form.date;
    setNotice(""); flow.move({ type: "edit" }); flow.move({ type: "review" });
    void flow.send(() => api.recordKey(env, { name, rotated_on: rotated, reason: form.reason.trim(), operation_id: op.current }), (r) => {
      onData(r); setNotice(`Recorded: ${key?.label ?? name} rotated on ${dayText(rotated)}.`); setForm({ name: "", date: "", reason: "" }); op.current = newId();
    });
  };

  const refused = flow.state.phase === "refused", errs = refused ? flow.state.errors ?? {} : {};
  const dateError = (attempted && checks.date) || errs.rotated_on || errs.date;
  const reasonError = (attempted && checks.reason) || errs.reason;
  const nameError = (attempted && checks.name) || errs.name;
  const formError = flow.state.phase === "failed" ? flow.state.message : refused && !dateError && !reasonError && !nameError ? flow.state.message : "";

  return (
    <section className="adm-card adm-stack" aria-label="Keys">
      <span className="adm-label">KEYS</span>
      <p className="adm-muted">When each provider key was last changed. Citely never sees the key itself: this only records the date you tell it. A key not changed for 90 days, or never recorded, is marked Overdue.</p>
      {notice && <p className="adm-note" role="status">{notice}</p>}
      {data.keys.length === 0 ? <p className="adm-empty">No keys are tracked on this server.</p> : (<>
        <div className="adm-table-wrap">
          <table className="adm-table" aria-label="Key rotation dates">
            <thead><tr><th scope="col">Key</th><th scope="col">Last rotated</th><th scope="col">Age</th><th scope="col">Status</th></tr></thead>
            <tbody>{data.keys.map((k) => (
              <tr key={k.name}>
                <td>{k.label}</td><td>{dayText(k.rotated_on)}</td><td>{ageText(k.age_days)}</td>
                <td>{k.overdue ? <span className="adm-status s-down"><i aria-hidden="true" />Overdue</span> : <span className="adm-status s-up"><i aria-hidden="true" />On time</span>}</td>
              </tr>))}
            </tbody>
          </table>
        </div>
        <form className="adm-stack adm-sub-form" aria-label="Record a key rotation" noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <span className="adm-label">RECORD A ROTATION</span>
          <div className="adm-form-grid">
            <div className="adm-field">
              <label htmlFor="safety-key">Key</label>
              <select id="safety-key" value={name} disabled={saving} aria-invalid={!!nameError} onChange={(e) => edit({ name: e.target.value })}>{data.keys.map((k) => <option key={k.name} value={k.name}>{k.label}</option>)}</select>
              {nameError && <small className="adm-error" role="alert">{nameError}</small>}
            </div>
            <div className="adm-field">
              <label htmlFor="safety-date">Date rotated</label>
              <input id="safety-date" type="date" max={today} value={form.date} disabled={saving} aria-invalid={!!dateError} aria-describedby={dateError ? "safety-date-error" : undefined}
                onChange={(e) => edit({ date: e.target.value })} />
              {dateError && <small id="safety-date-error" className="adm-error" role="alert">{dateError}</small>}
            </div>
          </div>
          <div className="adm-field">
            <label htmlFor="safety-key-reason">Reason (required, 3 to 300 characters; it is written to the activity log)</label>
            <textarea id="safety-key-reason" rows={2} maxLength={300} value={form.reason} disabled={saving} aria-invalid={!!reasonError} aria-describedby={reasonError ? "safety-key-reason-error" : undefined}
              onChange={(e) => edit({ reason: e.target.value })} />
            {reasonError && <small id="safety-key-reason-error" className="adm-error" role="alert">{reasonError}</small>}
          </div>
          {formError && <p className="adm-error" role="alert">{formError}</p>}
          <div className="adm-row"><button className="adm-btn primary" disabled={saving}>{saving ? "Recording…" : "Record rotation"}</button></div>
        </form>
      </>)}
    </section>
  );
}
