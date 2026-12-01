import * as Dialog from '@radix-ui/react-dialog';
import {
  ArrowLeft, ArrowRight, CirclePause, CirclePlay, Eye, Inbox, Plus, RefreshCw, RotateCw, Trash2, X,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { AccountPage, AccountSession, SessionAction } from '../api/admin';
import { useAdminApi } from '../api/auth';
import { CopyValue, ErrorNotice, Loading, Spinner } from '../components/ui';
import { errorMessage, formatDate, formatNumber, maskPhone } from '../format';
import fa from '../locales/fa.json';

const pageSize = 10;

const actionText = fa.actions satisfies Record<SessionAction, { title: string; description: string; success: string }>;

type SessionDialog = { kind: 'detail' | SessionAction; session: AccountSession };
type PageState = { status: 'loading' } | { status: 'ready'; page: AccountPage } | { status: 'failed'; message: string };
type DetailState = { status: 'loading' } | { status: 'ready'; session: AccountSession } | { status: 'failed'; message: string };

function Status({ session }: { session: AccountSession }) {
  return (
    <span className={`session-status session-status-${session.status}`}>
      <span aria-hidden="true" />{session.status === 'active' ? fa.sessions.active : fa.sessions.inactive}
    </span>
  );
}

function hasExpired(session: AccountSession): boolean {
  return Date.parse(session.code_expires_at) <= Date.now();
}

function SessionDetail({ id, onRegenerate }: { id: AccountSession['id']; onRegenerate: (session: AccountSession) => void }) {
  const api = useAdminApi();
  const [detail, setDetail] = useState<DetailState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void api.details(id, controller.signal).then((session) => {
      if (!controller.signal.aborted) setDetail({ status: 'ready', session });
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setDetail({ status: 'failed', message: errorMessage(failure) });
    });
    return () => controller.abort();
  }, [api, id, attempt]);

  if (detail.status === 'loading') return <Loading>{fa.sessions.detailsLoading}</Loading>;
  if (detail.status === 'failed') {
    return (
      <div className="form-stack">
        <ErrorNotice>{detail.message}</ErrorNotice>
        <button type="button" className="button button-secondary" onClick={() => {
          setDetail({ status: 'loading' });
          setAttempt((value) => value + 1);
        }}>{fa.common.retry}</button>
      </div>
    );
  }

  const { session } = detail;
  return (
    <>
      <dl className="session-detail">
        <div><dt>{fa.common.phone}</dt><dd><bdi dir="ltr" className="digits">{session.phone_number}</bdi></dd></div>
        <div><dt>{fa.sessions.sessionStatus}</dt><dd><Status session={session} /></dd></div>
        <div><dt>{fa.common.accessCode}</dt><dd><CopyValue key={session.code} value={session.code} label={fa.common.copyCode} /></dd></div>
        <div><dt>{fa.common.codeExpiry}</dt><dd>{formatDate(session.code_expires_at)}</dd></div>
        <div><dt>{fa.sessions.sessionCreatedAt}</dt><dd>{formatDate(session.created_at)}</dd></div>
        <div><dt>{fa.sessions.updatedAt}</dt><dd>{formatDate(session.updated_at)}</dd></div>
        <div><dt>{fa.sessions.lastValidatedAt}</dt><dd>{formatDate(session.last_validated_at)}</dd></div>
        <div><dt>{fa.sessions.failedAttempts}</dt><dd>{formatNumber(session.failed_attempt_count)}</dd></div>
      </dl>
      {hasExpired(session) && (
        <div className="detail-expired">
          <span>{fa.sessions.codeExpired}</span>
          <button type="button" className="button button-secondary" onClick={() => onRegenerate(session)}>
            <RotateCw size={17} aria-hidden="true" /> {actionText['regenerate-code'].title}
          </button>
        </div>
      )}
    </>
  );
}

export function SessionsPage() {
  const api = useAdminApi();
  const [state, setState] = useState<PageState>({ status: 'loading' });
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [dialog, setDialog] = useState<SessionDialog | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [notice, setNotice] = useState('');
  const mutation = useRef(false);
  const dialogTrigger = useRef<HTMLButtonElement | null>(null);
  const heading = useRef<HTMLHeadingElement | null>(null);

  const page = state.status === 'ready' ? state.page : null;

  useEffect(() => {
    const controller = new AbortController();
    void api.list(pageSize, offset, controller.signal).then((response) => {
      if (controller.signal.aborted) return;
      if (offset > 0 && response.items.length === 0) {
        const lastOffset = Math.floor((response.total - 1) / pageSize) * pageSize;
        setOffset(Math.max(0, Math.min(offset - pageSize, lastOffset)));
        return;
      }
      setState({ status: 'ready', page: response });
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setState({ status: 'failed', message: errorMessage(failure) });
    });
    return () => controller.abort();
  }, [api, offset, refresh]);

  function reload() {
    setState({ status: 'loading' });
    setRefresh((value) => value + 1);
  }

  function changePage(nextOffset: number) {
    setState({ status: 'loading' });
    setOffset(nextOffset);
  }

  function showDialog(kind: SessionDialog['kind'], session: AccountSession, trigger: HTMLButtonElement) {
    dialogTrigger.current = trigger;
    setDialogError(null);
    setDialog({ kind, session });
  }

  async function confirmAction() {
    if (!dialog || dialog.kind === 'detail' || mutation.current) return;
    mutation.current = true;
    setBusy(true);
    setDialogError(null);
    setNotice('');
    const { kind, session } = dialog;
    try {
      if (kind === 'delete') await api.remove(session.id);
      else await api.change(session.id, kind);
      setDialog(null);
      setNotice(actionText[kind].success);
      reload();
    } catch (failure) {
      setDialogError(errorMessage(failure));
    } finally {
      setBusy(false);
      mutation.current = false;
    }
  }

  return (
    <>
      <section className="page-heading" aria-labelledby="sessions-heading">
        <div>
          <h1 id="sessions-heading" ref={heading} tabIndex={-1}>{fa.sessions.title}</h1>
          <p className="muted">{fa.sessions.description}</p>
        </div>
        <Link className="button button-primary" to="/sessions/new"><Plus size={20} aria-hidden="true" /> {fa.sessions.new}</Link>
      </section>

      {notice && <p className="success-notice" role="status">{notice}</p>}
      <section className="surface" aria-labelledby="list-heading" aria-busy={state.status === 'loading'}>
        <div className="surface-header">
          <div className="surface-title">
            <h2 id="list-heading">{fa.sessions.list}</h2>
            {page && <span className="count-label">{formatNumber(page.total)} {fa.common.sessionNoun}</span>}
          </div>
          <button type="button" className="button button-quiet" onClick={reload} disabled={state.status === 'loading'}>
            <RefreshCw size={17} aria-hidden="true" /> {fa.sessions.refresh}
          </button>
        </div>

        {state.status === 'loading' && <Loading>{fa.sessions.loading}</Loading>}
        {state.status === 'failed' && (
          <div className="state-panel">
            <ErrorNotice>{state.message}</ErrorNotice>
            <button type="button" className="button button-secondary" onClick={reload}>{fa.common.retry}</button>
          </div>
        )}
        {page?.items.length === 0 && (
          <div className="state-panel empty-state">
            <span className="state-icon"><Inbox size={28} strokeWidth={1.7} aria-hidden="true" /></span>
            <h3>{fa.sessions.emptyTitle}</h3>
            <p className="muted">{fa.sessions.emptyDescription}</p>
            <Link className="button button-secondary" to="/sessions/new">{fa.sessions.firstSession}</Link>
          </div>
        )}
        {page && page.items.length > 0 && (
          <>
            <table className="sessions-table" role="table">
              <thead role="rowgroup">
                <tr role="row">
                  <th scope="col">{fa.common.phone}</th>
                  <th scope="col">{fa.common.accessCode}</th>
                  <th scope="col">{fa.sessions.status}</th>
                  <th scope="col">{fa.sessions.createdAt}</th>
                  <th scope="col">{fa.sessions.actions}</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {page.items.map((session) => {
                  const toggle = session.status === 'active' ? 'deactivate' : 'activate';
                  const ToggleIcon = toggle === 'activate' ? CirclePlay : CirclePause;
                  const expired = hasExpired(session);
                  const regenerateLabel = expired ? fa.sessions.codeExpiredAction : actionText['regenerate-code'].title;
                  return (
                    <tr key={session.id} role="row">
                      <td role="cell"><span className="mobile-table-label" aria-hidden="true">{fa.common.phone}</span><bdi dir="ltr" className="digits phone-cell">{maskPhone(session.phone_number)}</bdi></td>
                      <td role="cell"><span className="mobile-table-label" aria-hidden="true">{fa.common.accessCode}</span><CopyValue key={session.code} value={session.code} label={fa.common.copyCode} />{expired && <span className="expired-note">{fa.sessions.codeExpired}</span>}</td>
                      <td role="cell"><span className="mobile-table-label" aria-hidden="true">{fa.sessions.status}</span><Status session={session} /></td>
                      <td role="cell"><span className="mobile-table-label" aria-hidden="true">{fa.sessions.createdAt}</span><span className="date-cell">{formatDate(session.created_at)}</span></td>
                      <td role="cell">
                        <span className="mobile-table-label" aria-hidden="true">{fa.sessions.actions}</span>
                        <div className="row-actions">
                          <button type="button" className="icon-button" aria-label={fa.sessions.details} title={fa.sessions.details} onClick={(event) => showDialog('detail', session, event.currentTarget)}><Eye size={18} aria-hidden="true" /></button>
                          <button type="button" className={`icon-button${expired ? ' icon-button-expired' : ''}`} aria-label={regenerateLabel} title={regenerateLabel} onClick={(event) => showDialog('regenerate-code', session, event.currentTarget)}><RotateCw size={18} aria-hidden="true" /></button>
                          <button type="button" className="icon-button" aria-label={actionText[toggle].title} title={actionText[toggle].title} onClick={(event) => showDialog(toggle, session, event.currentTarget)}><ToggleIcon size={18} aria-hidden="true" /></button>
                          <button type="button" className="icon-button icon-button-danger" aria-label={actionText.delete.title} title={actionText.delete.title} onClick={(event) => showDialog('delete', session, event.currentTarget)}><Trash2 size={18} aria-hidden="true" /></button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {page.total > pageSize && (
              <nav className="pagination" aria-label={fa.sessions.pages}>
                <button type="button" className="button button-quiet" disabled={page.offset === 0} onClick={() => changePage(Math.max(0, page.offset - pageSize))}><ArrowRight size={17} aria-hidden="true" /> {fa.sessions.previousPage}</button>
                <span>{fa.sessions.range
                  .replace('{start}', formatNumber(page.offset + 1))
                  .replace('{end}', formatNumber(page.offset + page.items.length))
                  .replace('{total}', formatNumber(page.total))}</span>
                <button type="button" className="button button-quiet" disabled={page.offset + page.items.length >= page.total} onClick={() => changePage(page.offset + pageSize)}>{fa.sessions.nextPage} <ArrowLeft size={17} aria-hidden="true" /></button>
              </nav>
            )}
          </>
        )}
      </section>

      <Dialog.Root open={dialog !== null} onOpenChange={(open) => { if (!open && !busy) setDialog(null); }}>
        {dialog && (
          <Dialog.Portal>
            <Dialog.Overlay className="dialog-overlay" />
            <Dialog.Content
              className="dialog-content surface"
              onCloseAutoFocus={(event) => {
                event.preventDefault();
                const trigger = dialogTrigger.current;
                if (trigger?.isConnected) trigger.focus();
                else heading.current?.focus();
              }}
              onEscapeKeyDown={(event) => { if (busy) event.preventDefault(); }}
              onPointerDownOutside={(event) => { if (busy) event.preventDefault(); }}
            >
              <div className="dialog-heading">
                <Dialog.Title>{dialog.kind === 'detail' ? fa.sessions.details : actionText[dialog.kind].title}</Dialog.Title>
                <Dialog.Close asChild><button type="button" className="icon-button" aria-label={fa.common.close} disabled={busy}><X size={21} aria-hidden="true" /></button></Dialog.Close>
              </div>
              <Dialog.Description className="muted">
                {dialog.kind === 'detail' ? fa.sessions.detailsDescription : actionText[dialog.kind].description}
              </Dialog.Description>
              {dialog.kind === 'detail' ? <SessionDetail key={dialog.session.id} id={dialog.session.id} onRegenerate={(session) => setDialog({ kind: 'regenerate-code', session })} /> : (
                <>
                  <p className="confirm-account">{fa.common.phone} <bdi dir="ltr" className="digits">{maskPhone(dialog.session.phone_number)}</bdi></p>
                  {dialogError && <ErrorNotice>{dialogError}</ErrorNotice>}
                  <div className="dialog-actions">
                    <Dialog.Close asChild><button type="button" className="button button-secondary" disabled={busy}>{fa.common.cancel}</button></Dialog.Close>
                    <button type="button" className={`button ${dialog.kind === 'delete' ? 'button-danger' : 'button-primary'}`} disabled={busy} onClick={() => { void confirmAction(); }}>
                      {busy && <Spinner size={17} />}{busy ? fa.common.processing : fa.common.confirm}
                    </button>
                  </div>
                </>
              )}
            </Dialog.Content>
          </Dialog.Portal>
        )}
      </Dialog.Root>
    </>
  );
}
