import { ArrowRight, CircleCheck, KeyRound } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../api/admin';
import { useAdminApi } from '../api/auth';
import { ErrorNotice, SizeTransition, Spinner } from '../components/ui';
import { errorMessage } from '../format';
import fa from '../locales/fa.json';

type PasswordField = 'current_password' | 'new_password' | 'confirm_password';
type Feedback = { kind: 'success' } | { kind: 'error'; message: string; field?: PasswordField };

const minPasswordLength = 12;
const maxPasswordLength = 1024;

export function PasswordPage() {
  const api = useAdminApi();
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const currentPassword = String(values.get('current_password') ?? '');
    const newPassword = String(values.get('new_password') ?? '');
    const confirmation = String(values.get('confirm_password') ?? '');

    if (!currentPassword) {
      setFeedback({ kind: 'error', field: 'current_password', message: fa.password.currentRequired });
      return;
    }
    if ([...newPassword].length < minPasswordLength) {
      setFeedback({ kind: 'error', field: 'new_password', message: fa.password.lengthHint });
      return;
    }
    if (confirmation !== newPassword) {
      setFeedback({ kind: 'error', field: 'confirm_password', message: fa.password.mismatch });
      return;
    }

    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setFeedback(null);
    try {
      await api.changePassword(currentPassword, newPassword, controller.signal);
      if (!controller.signal.aborted) {
        form.reset();
        setFeedback({ kind: 'success' });
      }
    } catch (failure) {
      if (!controller.signal.aborted) {
        const field = failure instanceof ApiError && failure.code === 'INVALID_CURRENT_PASSWORD' ? 'current_password' : undefined;
        setFeedback({ kind: 'error', field, message: errorMessage(failure) });
      }
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const invalidField = feedback?.kind === 'error' ? feedback.field : undefined;

  return (
    <div className="password-page">
      <Link to="/" className="back-link"><ArrowRight size={17} aria-hidden="true" /> {fa.common.backToSessions}</Link>
      <div className="page-heading"><h1 id="password-heading">{fa.password.title}</h1></div>
      <section className="surface flow-surface" aria-labelledby="password-heading">
        <SizeTransition>
          <form className="form-stack appear" onSubmit={(event) => { void submit(event); }} onChange={() => setFeedback(null)} noValidate>
            <label className="field">
              <span>{fa.password.current}</span>
              <input type="password" dir="ltr" name="current_password" autoComplete="current-password" required maxLength={maxPasswordLength} disabled={busy} aria-invalid={invalidField === 'current_password'} />
            </label>
            <div className="field">
              <label htmlFor="new-password">{fa.password.new}</label>
              <input id="new-password" type="password" dir="ltr" name="new_password" autoComplete="new-password" required minLength={minPasswordLength} maxLength={maxPasswordLength} disabled={busy} aria-invalid={invalidField === 'new_password'} aria-describedby="password-length-hint" />
              <span className="field-hint" id="password-length-hint">{fa.password.lengthHint}</span>
            </div>
            <label className="field">
              <span>{fa.password.confirm}</span>
              <input type="password" dir="ltr" name="confirm_password" autoComplete="new-password" required maxLength={maxPasswordLength} disabled={busy} aria-invalid={invalidField === 'confirm_password'} />
            </label>
            {feedback?.kind === 'error' && <ErrorNotice>{feedback.message}</ErrorNotice>}
            {feedback?.kind === 'success' && (
              <p className="success-notice password-success appear" role="status"><CircleCheck size={19} aria-hidden="true" /> {fa.password.success}</p>
            )}
            <div className="form-actions">
              <button type="submit" className="button button-primary" disabled={busy}>
                {busy ? <Spinner size={18} /> : <KeyRound size={18} aria-hidden="true" />} {busy ? fa.common.processing : fa.password.submit}
              </button>
            </div>
          </form>
        </SizeTransition>
      </section>
    </div>
  );
}
