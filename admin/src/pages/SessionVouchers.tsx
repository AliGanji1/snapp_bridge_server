import { RefreshCw, RotateCw, Store, TicketPercent } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import type { KeyboardEvent } from 'react';
import type { AccountSession, SessionVouchers as VoucherList } from '../api/admin';
import { useAdminApi } from '../api/auth';
import { CopyValue, ErrorNotice, Loading, Spinner } from '../components/ui';
import { errorMessage, formatNumber } from '../format';
import fa from '../locales/fa.json';

type Voucher = VoucherList['vouchers'][number];
type Category = VoucherList['categories'][number];
type VoucherState = { data: VoucherList | null; loading: boolean; error: string | null };

function VoucherIcon({ src, fallback: Fallback = TicketPercent }: { src: string | null; fallback?: typeof TicketPercent }) {
  const [failed, setFailed] = useState(false);
  return src && !failed ? (
    <img className="voucher-icon" src={src} alt="" referrerPolicy="no-referrer" onError={() => setFailed(true)} />
  ) : <Fallback className="voucher-icon" aria-hidden="true" />;
}

function VoucherCard({ voucher }: { voucher: Voucher }) {
  return (
    <article className="voucher-card">
      {(voucher.venture_icon || voucher.venture_title) && (
        <div className="voucher-venture">
          <VoucherIcon key={voucher.venture_icon} src={voucher.venture_icon} fallback={Store} />
          {voucher.venture_title}
        </div>
      )}
      <h3>{voucher.title}</h3>
      {voucher.badges.length > 0 && (
        <ul className="voucher-badges">
          {voucher.badges.map((badge, index) => <li key={index}>{badge}</li>)}
        </ul>
      )}
      <div className="voucher-code">
        <span>{fa.vouchers.code}</span>
        {voucher.promotion_code ? (
          <CopyValue key={voucher.promotion_code} value={voucher.promotion_code} label={fa.vouchers.copyCode} />
        ) : <span>—</span>}
      </div>
      <dl className="voucher-terms">
        <div>
          <dt>{fa.vouchers.remaining}</dt>
          <dd>{voucher.remain_use_times === null ? '—' : fa.vouchers.uses.replace('{number}', formatNumber(voucher.remain_use_times))}</dd>
        </div>
        <div>
          <dt>{fa.vouchers.discount}</dt>
          <dd>{voucher.discount_price === null ? '—' : fa.vouchers.toman.replace('{number}', formatNumber(voucher.discount_price))}</dd>
        </div>
      </dl>
    </article>
  );
}

function VoucherTabs({ categories, activeId, id, onSelect }: {
  categories: Category[]; activeId: number; id: string; onSelect: (id: number) => void;
}) {
  function moveFocus(event: KeyboardEvent<HTMLDivElement>) {
    let index = categories.findIndex((category) => category.id === activeId);
    switch (event.key) {
      case 'ArrowLeft': index += 1; break;
      case 'ArrowRight': index -= 1; break;
      case 'Home': index = 0; break;
      case 'End': index = categories.length - 1; break;
      default: return;
    }
    const next = categories[(index + categories.length) % categories.length];
    if (!next) return;
    event.preventDefault();
    onSelect(next.id);
    document.getElementById(`${id}-${next.id}`)?.focus();
  }

  return (
    <div className="voucher-tabs" role="tablist" aria-label={fa.vouchers.categories} onKeyDown={moveFocus}>
      {categories.map((category) => (
        <button
          key={category.id} id={`${id}-${category.id}`} type="button" className="button voucher-tab" role="tab"
          aria-selected={category.id === activeId} aria-controls={id} tabIndex={category.id === activeId ? 0 : -1}
          onClick={() => onSelect(category.id)}
        >
          <VoucherIcon key={category.selected_icon} src={category.selected_icon} />
          {category.title}
        </button>
      ))}
    </div>
  );
}

export function SessionVouchers({ id }: { id: AccountSession['id'] }) {
  const api = useAdminApi();
  const panelId = useId();
  const [state, setState] = useState<VoucherState>({ data: null, loading: true, error: null });
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void api.vouchers(id, attempt > 0, controller.signal).then((data) => {
      if (!controller.signal.aborted) setState({ data, loading: false, error: null });
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) {
        setState((current) => ({ ...current, loading: false, error: errorMessage(failure) }));
      }
    });
    return () => controller.abort();
  }, [api, id, attempt]);

  function refresh() {
    setState((current) => ({ ...current, loading: true, error: null }));
    setAttempt((value) => value + 1);
  }

  const { data, loading, error } = state;
  const categories = data?.categories ?? [];
  const active = categories.find((category) => category.id === selected)
    ?? categories.find((category) => category.id === 0) ?? categories[0];
  const activeId = active?.id ?? 0;
  const vouchers = data?.vouchers.filter((voucher) => activeId === 0 || voucher.categories.includes(activeId)) ?? [];

  return (
    <div className="voucher-view" aria-busy={loading && data !== null}>
      <div className="voucher-toolbar">
        {active && <VoucherTabs categories={categories} activeId={activeId} id={panelId} onSelect={setSelected} />}
        <button type="button" className="button button-refresh" disabled={loading} onClick={refresh}>
          {loading && data ? <Spinner size={17} /> : <RefreshCw size={17} aria-hidden="true" />} {fa.vouchers.refresh}
        </button>
      </div>
      {error && (
        <div className="voucher-error appear">
          <ErrorNotice>{error}</ErrorNotice>
          <button type="button" className="button button-secondary" onClick={refresh}><RotateCw size={17} aria-hidden="true" /> {fa.common.retry}</button>
        </div>
      )}
      {!data && loading && <Loading>{fa.vouchers.loading}</Loading>}
      {data && (
        <div id={panelId} role={active ? 'tabpanel' : undefined} aria-labelledby={active ? `${panelId}-${activeId}` : undefined} tabIndex={active ? 0 : undefined}>
          {vouchers.length > 0 ? (
            <div className="voucher-grid appear" key={activeId}>
              {vouchers.map((voucher, index) => <VoucherCard key={`${voucher.promotion_code}-${index}`} voucher={voucher} />)}
            </div>
          ) : (
            <div className="state-panel voucher-empty appear" role="status" key={activeId}>
              <span className="state-icon"><TicketPercent size={24} aria-hidden="true" /></span>
              <p>{data.vouchers.length ? fa.vouchers.categoryEmpty : fa.vouchers.empty}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
