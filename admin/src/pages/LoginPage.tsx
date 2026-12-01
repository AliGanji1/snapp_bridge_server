import { useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowLeft, Eye, EyeOff, ShieldCheck } from 'lucide-react';
import { login } from '../api/admin';
import { useAuthentication } from '../api/auth';
import { Brand, ErrorNotice, Spinner } from '../components/ui';
import { errorMessage } from '../format';
import fa from '../locales/fa.json';

export function LoginPage() {
  const { signIn } = useAuthentication();
  const submitting = useRef(false);
  const [passwordVisible, setPasswordVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError(null);
    const form = new FormData(event.currentTarget);
    const username = String(form.get('username')).trim();
    const password = String(form.get('password'));
    try {
      if (!username) {
        setError(fa.login.usernameRequired);
        return;
      }
      signIn(await login(username, password));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
      submitting.current = false;
    }
  }

  return (
    <main className="login-layout">
      <div className="login-content">
        <Brand />
        <div className="login-card">
          <h1>{fa.login.title}</h1>
          <p className="muted">{fa.login.description}</p>
          <form className="form-stack" onSubmit={(event) => { void submit(event); }}>
            <label className="field">
              <span>{fa.login.username}</span>
              <input name="username" autoComplete="username" dir="ltr" spellCheck={false} required maxLength={80} />
            </label>
            <label className="field" htmlFor="password">
              <span>{fa.login.password}</span>
            </label>
            <div className="password-field">
              <input id="password" type={passwordVisible ? 'text' : 'password'} name="password" autoComplete="current-password" dir="ltr" required maxLength={1024} />
              <button type="button" className="icon-button" aria-label={passwordVisible ? fa.login.hidePassword : fa.login.showPassword} onClick={() => setPasswordVisible((value) => !value)}>
                {passwordVisible ? <EyeOff size={19} aria-hidden="true" /> : <Eye size={19} aria-hidden="true" />}
              </button>
            </div>
            {error && <ErrorNotice>{error}</ErrorNotice>}
            <button type="submit" className="button button-primary login-submit" disabled={busy}>
              {busy ? <Spinner size={18} /> : <ArrowLeft size={18} aria-hidden="true" />}
              {busy ? fa.login.submitting : fa.login.submit}
            </button>
          </form>
        </div>
      </div>
      <aside className="login-aside" aria-hidden="true">
        <div className="login-orbit login-orbit-outer" />
        <div className="login-orbit login-orbit-inner" />
        <span className="login-emblem"><ShieldCheck size={54} strokeWidth={1.55} /></span>
        <p>{fa.login.heroTitle}<br />{fa.login.heroSubtitle}</p>
      </aside>
    </main>
  );
}
