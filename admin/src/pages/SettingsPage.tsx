import { ArrowRight, CircleCheck, Headset, Save } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../api/admin';
import { useAdminApi } from '../api/auth';
import { PasswordForm } from '../components/PasswordForm';
import { ErrorNotice, Loading, SizeTransition, Spinner } from '../components/ui';
import { errorMessage } from '../format';
import fa from '../locales/fa.json';

type Feedback = { kind: 'success'; message: string } | { kind: 'error'; message: string; invalid?: boolean };

function SupportSettingsForm() {
  const api = useAdminApi();
  const [input, setInput] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void api.settings(controller.signal).then(({ support_url }) => {
      if (!controller.signal.aborted) setInput(support_url ?? '');
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setFeedback({ kind: 'error', message: errorMessage(failure) });
    });
    return () => controller.abort();
  }, [api, attempt]);

  useEffect(() => () => request.current?.abort(), []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current || input === null) return;
    const controller = new AbortController();
    request.current = controller;
    setSaving(true);
    setFeedback(null);
    try {
      const { support_url } = await api.updateSupportUrl(input.trim() || null, controller.signal);
      if (!controller.signal.aborted) {
        setInput(support_url ?? '');
        setFeedback({ kind: 'success', message: support_url === null ? fa.settings.supportRemoved : fa.settings.supportSaved });
      }
    } catch (failure) {
      if (!controller.signal.aborted) {
        const invalid = failure instanceof ApiError && failure.code === 'INVALID_REQUEST';
        setFeedback({ kind: 'error', message: invalid ? fa.settings.supportInvalid : errorMessage(failure), invalid });
      }
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setSaving(false);
    }
  }

  function retry() {
    setFeedback(null);
    setAttempt((value) => value + 1);
  }

  return (
    <section className="surface flow-surface" aria-labelledby="support-heading">
      <div className="settings-heading">
        <span className="state-icon"><Headset size={22} aria-hidden="true" /></span>
        <h2 id="support-heading">{fa.settings.supportTitle}</h2>
      </div>
      <SizeTransition>
        {input !== null ? (
          <form className="form-stack appear" onSubmit={(event) => { void save(event); }}>
            <div className="field">
              <label htmlFor="support-url">{fa.settings.supportUrl}</label>
              <input
                id="support-url" type="text" inputMode="url" dir="ltr" autoComplete="off" spellCheck={false}
                placeholder="https://t.me/support_team" maxLength={2048} value={input} disabled={saving}
                aria-describedby="support-url-hint" aria-invalid={feedback?.kind === 'error' && feedback.invalid === true}
                onChange={(event) => { setInput(event.target.value); setFeedback(null); }}
              />
              <span className="field-hint" id="support-url-hint">{fa.settings.supportHint}</span>
            </div>
            {feedback?.kind === 'error' && <ErrorNotice>{feedback.message}</ErrorNotice>}
            {feedback?.kind === 'success' && (
              <p className="success-notice form-success appear" role="status"><CircleCheck size={19} aria-hidden="true" /> {feedback.message}</p>
            )}
            <div className="form-actions">
              <button type="submit" className="button button-primary" disabled={saving}>
                {saving ? <Spinner size={18} /> : <Save size={18} aria-hidden="true" />} {saving ? fa.common.processing : fa.settings.supportSave}
              </button>
            </div>
          </form>
        ) : feedback?.kind === 'error' ? (
          <div className="form-stack">
            <ErrorNotice>{feedback.message}</ErrorNotice>
            <div className="form-actions"><button type="button" className="button button-secondary" onClick={retry}>{fa.common.retry}</button></div>
          </div>
        ) : <Loading>{fa.settings.loading}</Loading>}
      </SizeTransition>
    </section>
  );
}

export function SettingsPage() {
  return (
    <div className="settings-page">
      <Link to="/" className="back-link"><ArrowRight size={17} aria-hidden="true" /> {fa.common.backToSessions}</Link>
      <div className="page-heading"><h1>{fa.settings.title}</h1></div>
      <div className="settings-sections">
        <SupportSettingsForm />
        <PasswordForm />
      </div>
    </div>
  );
}
