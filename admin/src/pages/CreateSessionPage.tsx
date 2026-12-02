import { ArrowLeft, ArrowRight, Check, CircleCheck, Clock3, Phone, Radio, RotateCw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../api/admin';
import type { AccountSession, OtpStart } from '../api/admin';
import { useAdminApi } from '../api/auth';
import { CopyValue, ErrorNotice, SizeTransition, Spinner } from '../components/ui';
import { errorMessage, formatNumber, normalizePhone } from '../format';
import fa from '../locales/fa.json';

type FlowStep = { kind: 'phone' } | { kind: 'verify'; login: OtpStart; expiresAt: number; phone: string } | { kind: 'done'; session: AccountSession };
type VerificationStep = Extract<FlowStep, { kind: 'verify' }>;

const countdownSeconds = new Intl.NumberFormat('fa-IR', { minimumIntegerDigits: 2 });

function countdown(remaining: number): string {
  return `${formatNumber(Math.floor(remaining / 60))}:${countdownSeconds.format(remaining % 60)}`;
}

function OtpVerification({ step, onCompleted, onRestart }: {
  step: VerificationStep;
  onCompleted: (session: AccountSession) => void;
  onRestart: () => void;
}) {
  const api = useAdminApi();
  const [remaining, setRemaining] = useState(() => Math.max(0, Math.ceil((step.expiresAt - Date.now()) / 1000)));
  const [error, setError] = useState<string | null>(null);
  const [recovering, setRecovering] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const { login, expiresAt } = step;
    const interval = Math.max(3, login.poll_interval) * 1000;
    let timeout: number | undefined;
    const deadline = window.setTimeout(() => {
      setRemaining(0);
      stop(errorMessage(new ApiError('OTP_EXPIRED', 410)));
    }, Math.max(0, expiresAt - Date.now()));
    const clock = window.setInterval(() => {
      setRemaining(Math.max(0, Math.ceil((expiresAt - Date.now()) / 1000)));
    }, 500);

    function cleanup() {
      controller.abort();
      window.clearTimeout(deadline);
      window.clearTimeout(timeout);
      window.clearInterval(clock);
    }

    function stop(message: string) {
      cleanup();
      setError(message);
    }

    function schedule(delay: number) {
      timeout = window.setTimeout(() => { void poll(); }, delay);
    }

    async function poll() {
      if (Date.now() >= expiresAt) {
        stop(errorMessage(new ApiError('OTP_EXPIRED', 410)));
        return;
      }
      try {
        const result = await api.pollOtp(login.login_id, controller.signal);
        if (controller.signal.aborted) return;
        if (result.status === 'completed') {
          onCompleted(result.session);
          return;
        }
        setRecovering(false);
        schedule(interval);
      } catch (failure) {
        if (controller.signal.aborted) return;
        if (failure instanceof ApiError && (failure.status === 0 || failure.status === 429 || failure.status >= 500)) {
          setRecovering(true);
          schedule(Math.max(interval, (failure.retryAfter ?? 0) * 1000));
        } else {
          stop(errorMessage(failure));
        }
      }
    }

    schedule(interval);
    return cleanup;
  }, [api, onCompleted, step]);

  return (
    <div className="form-stack appear">
      <div className="step-heading">
        <div className="state-icon"><Radio size={24} aria-hidden="true" /></div>
        <div>
          <h2>{fa.create.dial}</h2>
          <p className="muted">{fa.create.dialBeforePhone} <bdi dir="ltr" className="digits strong">{step.phone}</bdi> {fa.create.dialAfterPhone}</p>
        </div>
      </div>
      <CopyValue value={step.login.recipient} label={fa.create.copyUssd} prominent />
      {error ? <ErrorNotice>{error}</ErrorNotice> : (
        <div className="otp-status">
          <div role="status"><Spinner size={18} /> {recovering ? fa.create.reconnecting : fa.create.waiting}</div>
          <div className="countdown"><Clock3 size={17} aria-hidden="true" /><bdi dir="ltr">{countdown(remaining)}</bdi></div>
        </div>
      )}
      <div className="form-actions">
        {error ? (
          <button type="button" className="button button-primary" onClick={onRestart}><RotateCw size={18} aria-hidden="true" /> {fa.common.retry}</button>
        ) : (
          <button type="button" className="button button-secondary" onClick={onRestart}>{fa.create.changePhone}</button>
        )}
      </div>
    </div>
  );
}

export function CreateSessionPage() {
  const api = useAdminApi();
  const [step, setStep] = useState<FlowStep>({ kind: 'phone' });
  const [phoneInput, setPhoneInput] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  const complete = useCallback((session: AccountSession) => setStep({ kind: 'done', session }), []);

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current) return;
    const phone = normalizePhone(phoneInput);
    if (!phone) {
      setError(fa.create.invalidPhone);
      return;
    }

    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setError(null);
    try {
      const login = await api.startOtp(phone, controller.signal);
      if (!controller.signal.aborted) setStep({ kind: 'verify', login, phone, expiresAt: Date.now() + login.expires_in * 1000 });
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <div className="create-page">
      <Link to="/" className="back-link"><ArrowRight size={17} aria-hidden="true" /> {fa.common.backToSessions}</Link>
      <div className="create-heading">
        <h1>{fa.create.title}</h1>
        <p className="muted">{fa.create.description}</p>
      </div>
      <ol className="steps" aria-label={fa.create.steps}>
        <li className={step.kind === 'phone' ? 'current' : 'complete'} aria-current={step.kind === 'phone' ? 'step' : undefined}>
          <span aria-hidden="true">{step.kind === 'phone' ? formatNumber(1) : <Check size={15} />}</span> {fa.common.phone}
        </li>
        <li className={step.kind === 'verify' ? 'current' : step.kind === 'done' ? 'complete' : ''} aria-current={step.kind === 'verify' ? 'step' : undefined}>
          <span aria-hidden="true">{step.kind === 'done' ? <Check size={15} /> : formatNumber(2)}</span> {fa.create.stepsVerify}
        </li>
        <li className={step.kind === 'done' ? 'current complete' : ''} aria-current={step.kind === 'done' ? 'step' : undefined}><span aria-hidden="true">{formatNumber(3)}</span> {fa.create.stepsCode}</li>
      </ol>
      <section className="surface flow-surface">
        <SizeTransition>
          {step.kind === 'phone' && (
            <form onSubmit={(event) => { void start(event); }} className="form-stack appear" noValidate>
              <div className="step-heading">
                <div className="state-icon"><Phone size={24} aria-hidden="true" /></div>
                <div><h2>{fa.create.phoneTitle}</h2><p className="muted">{fa.create.phoneDescription}</p></div>
              </div>
              <label className="field">
                <span>{fa.common.phone}</span>
                <input type="tel" inputMode="tel" autoComplete="tel" value={phoneInput} dir="ltr" placeholder="09123456789" maxLength={28} disabled={busy} required aria-invalid={Boolean(error)} onChange={(event) => { setPhoneInput(event.target.value); setError(null); }} />
              </label>
              {error && <ErrorNotice>{error}</ErrorNotice>}
              <div className="form-actions">
                <button type="submit" className="button button-primary" disabled={busy}>
                  {busy ? <Spinner size={18} /> : <ArrowRight size={18} aria-hidden="true" />}{busy ? fa.create.submitting : fa.create.submit}
                </button>
              </div>
            </form>
          )}
          {step.kind === 'verify' && <OtpVerification step={step} onCompleted={complete} onRestart={() => setStep({ kind: 'phone' })} />}
          {step.kind === 'done' && (
            <div className="form-stack appear">
              <div className="step-heading" role="status">
                <div className="state-icon"><CircleCheck size={26} aria-hidden="true" /></div>
                <div><h2>{fa.create.complete}</h2><p className="muted">{fa.create.completeDescription}</p></div>
              </div>
              <CopyValue value={step.session.code} label={fa.common.copyCode} prominent />
              <div className="form-actions"><Link to="/" className="button button-primary">{fa.create.showSessions} <ArrowLeft size={18} aria-hidden="true" /></Link></div>
            </div>
          )}
        </SizeTransition>
      </section>
    </div>
  );
}
