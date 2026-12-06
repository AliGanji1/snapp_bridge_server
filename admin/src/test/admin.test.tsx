import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AccountSession, SessionVouchers } from '../api/admin';
import { adminApiUrl } from '../api/config';
import { App } from '../app';
import fa from '../locales/fa.json';

const session = {
  id: 'session-1',
  phone_number: '09123456789',
  code: '0012345678',
  status: 'active',
  created_at: '2026-11-23T09:05:00Z',
  updated_at: '2026-11-23T09:05:00Z',
  last_validated_at: null,
  failed_attempt_count: 0,
} satisfies AccountSession;

const start = { login_id: 'login-1', recipient: '*780*1551*1514033#', expires_in: 30, poll_interval: 3 };
const vouchers = {
  categories: [
    { id: 0, title: 'همه', selected_icon: 'https://cdn.snapp.ir/all.png' },
    { id: 3, title: 'سفر', selected_icon: 'https://cdn.snapp.ir/ride.png' },
    { id: 4, title: 'غذا', selected_icon: null },
  ],
  vouchers: [
    {
      title: 'تخفیف سفر شهری', badges: ['ویژهٔ این حساب', 'اعتبار محدود'], categories: [3],
      promotion_code: 'RIDE-20000', venture_icon: 'https://cdn.snapp.ir/taxi.png', venture_title: 'اسنپ خودرو',
      remain_use_times: 2, discount_price: 20000,
    },
    {
      title: 'تخفیف سفارش غذا', badges: [], categories: [4], promotion_code: 'FOOD-10000',
      venture_icon: null, venture_title: 'اسنپ‌فود', remain_use_times: 0, discount_price: 10000,
    },
  ],
} satisfies SessionVouchers;
const fetchMock = vi.fn<typeof fetch>();
const api = 'http://localhost:18000/api/admin';

function json(data: unknown, status = 200, headers?: HeadersInit) {
  return Response.json(data, { status, headers });
}

function list(items: AccountSession[]) {
  return json({ items, limit: 10, offset: 0, total: items.length });
}

function openApp(path: string, authenticated = false) {
  if (authenticated) {
    sessionStorage.setItem('snapp-bridge.admin', JSON.stringify({ token: 'test-admin-token', expiresAt: Date.now() + 600_000 }));
  }
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
}

async function enterPhone(phone: string) {
  await act(async () => {
    fireEvent.change(screen.getByRole('textbox', { name: fa.common.phone }), { target: { value: phone } });
    fireEvent.click(screen.getByRole('button', { name: fa.create.submit }));
  });
}

beforeEach(() => {
  sessionStorage.clear();
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('admin sign-in', () => {
  it('reports invalid credentials and enters the dashboard after signing in', async () => {
    fetchMock
      .mockResolvedValueOnce(json({ error: { code: 'INVALID_CREDENTIALS' } }, 401))
      .mockResolvedValueOnce(json({ access_token: 'test-admin-token', token_type: 'bearer', expires_in: 300 }))
      .mockResolvedValueOnce(list([]));
    const user = userEvent.setup();
    openApp('/');

    await user.type(await screen.findByLabelText(fa.login.password), 'test-password');
    expect(screen.queryByRole('textbox')).toBeNull();
    await user.click(screen.getByRole('button', { name: fa.login.submit }));
    expect(await screen.findByRole('alert')).toHaveTextContent(fa.errors.INVALID_CREDENTIALS);
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`${api}/login`);
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe('{"password":"test-password"}');

    await user.click(screen.getByRole('button', { name: fa.login.submit }));
    expect(await screen.findByRole('heading', { name: fa.sessions.emptyTitle })).toBeVisible();
    const request = fetchMock.mock.calls[2];
    expect(request?.[0]).toBe(`${api}/sessions?limit=10&offset=0`);
    expect(new Headers(request?.[1]?.headers).get('Authorization')).toBe('Bearer test-admin-token');
  });

  it('discards the browser session when the API rejects the token', async () => {
    fetchMock.mockResolvedValueOnce(json({ error: { code: 'INVALID_ADMIN_TOKEN' } }, 401));
    openApp('/', true);

    expect(await screen.findByRole('heading', { name: fa.login.title })).toBeVisible();
    expect(sessionStorage.getItem('snapp-bridge.admin')).toBeNull();
  });
});

describe('direct API configuration', () => {
  it('uses the panel hostname and the configured port or an explicit origin', () => {
    const port = document.createElement('meta');
    port.name = 'bridge-api-port';
    port.content = '9123';
    document.head.append(port);
    const origin = document.createElement('meta');
    origin.name = 'bridge-api-origin';
    origin.content = 'http://api.example.test:8040';
    try {
      expect(adminApiUrl('/login')).toBe('http://localhost:9123/api/admin/login');
      document.head.append(origin);
      expect(adminApiUrl('/login')).toBe('http://api.example.test:8040/api/admin/login');
    } finally {
      port.remove();
      origin.remove();
    }
  });
});

describe('sessions dashboard', () => {
  it('masks numbers in the table, loads details, and refreshes after regenerating a code', async () => {
    const regenerated = { ...session, code: '0987654321' };
    fetchMock
      .mockResolvedValueOnce(list([session]))
      .mockResolvedValueOnce(json(session))
      .mockResolvedValueOnce(json(regenerated))
      .mockResolvedValueOnce(list([regenerated]));
    const user = userEvent.setup();
    openApp('/', true);

    expect(await screen.findByText('0912••••789')).toBeVisible();
    expect(screen.queryByText(session.phone_number)).toBeNull();
    expect(screen.getByText(session.code)).toBeVisible();

    await user.click(screen.getByRole('button', { name: fa.sessions.details }));
    const detail = await screen.findByRole('dialog', { name: fa.sessions.details });
    expect(await within(detail).findByText(session.phone_number)).toBeVisible();
    await user.click(within(detail).getByRole('button', { name: fa.common.close }));

    await user.click(screen.getByRole('button', { name: fa.actions['regenerate-code'].title }));
    const confirmation = await screen.findByRole('dialog', { name: fa.actions['regenerate-code'].title });
    await user.click(within(confirmation).getByRole('button', { name: fa.common.confirm }));

    expect(await screen.findByText(regenerated.code)).toBeVisible();
    expect(screen.queryByText(session.code)).toBeNull();
    expect(fetchMock.mock.calls[2]?.[0]).toBe(`${api}/sessions/${session.id}/regenerate-code`);
    expect(fetchMock.mock.calls[2]?.[1]?.method).toBe('POST');
  });

  it('offers a retry after the list request fails', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('Network failure')).mockResolvedValueOnce(list([]));
    const user = userEvent.setup();
    openApp('/', true);

    expect(await screen.findByRole('alert')).toHaveTextContent(fa.errors.NETWORK_ERROR);
    await user.click(screen.getByRole('button', { name: fa.common.retry }));
    expect(await screen.findByRole('heading', { name: fa.sessions.emptyTitle })).toBeVisible();
  });

  it('confirms removal and automatically dismisses feedback', async () => {
    fetchMock
      .mockResolvedValueOnce(list([session]))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(list([]));
    const user = userEvent.setup();
    openApp('/', true);

    expect(await screen.findByText(fa.sessions.active)).toBeVisible();
    await user.click(screen.getByRole('button', { name: fa.actions.delete.title }));
    const confirmation = await screen.findByRole('dialog', { name: fa.actions.delete.title });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    vi.useFakeTimers();
    await act(async () => { fireEvent.click(within(confirmation).getByRole('button', { name: fa.common.confirm })); });

    const notice = screen.getByText(fa.actions.delete.success).closest('[role="status"]');
    expect(notice).toHaveAttribute('aria-hidden', 'false');
    expect(screen.getByRole('heading', { name: fa.sessions.emptyTitle })).toBeVisible();
    await act(async () => { await vi.advanceTimersByTimeAsync(4200); });
    expect(notice).toHaveAttribute('aria-hidden', 'true');
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`${api}/sessions/${session.id}`);
    expect(fetchMock.mock.calls[1]?.[1]?.method).toBe('DELETE');
  });

  it('uses document copy when the browser clipboard is unavailable', async () => {
    const copy = vi.fn(() => {
      expect(document.activeElement).toHaveValue(session.code);
      return true;
    });
    const clipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined });
    Object.defineProperty(document, 'execCommand', { configurable: true, value: copy });
    fetchMock.mockResolvedValueOnce(list([session]));
    openApp('/', true);
    try {
      fireEvent.click(await screen.findByRole('button', { name: fa.common.copyCode }));
      expect(copy).toHaveBeenCalledWith('copy');
      expect(document.body.querySelector('textarea')).toBeNull();
      expect(screen.getByText(fa.common.copied)).toBeInTheDocument();
    } finally {
      if (clipboard) Object.defineProperty(navigator, 'clipboard', clipboard);
      else Reflect.deleteProperty(navigator, 'clipboard');
      Reflect.deleteProperty(document, 'execCommand');
    }
  });
});

describe('session vouchers', () => {
  it('loads all vouchers, filters with RTL tabs, and copies the selected voucher code', async () => {
    let finishLoad: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => { finishLoad = resolve; });
    fetchMock.mockResolvedValueOnce(list([session])).mockReturnValueOnce(pending);
    const user = userEvent.setup();
    const copy = vi.spyOn(navigator.clipboard, 'writeText');
    openApp('/', true);

    const trigger = await screen.findByRole('button', { name: fa.vouchers.title });
    await user.click(trigger);
    const dialog = within(screen.getByRole('dialog', { name: fa.vouchers.title }));
    expect(dialog.getByText(fa.vouchers.loading)).toBeVisible();
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`${api}/sessions/${session.id}/vouchers`);
    await act(async () => { finishLoad(json(vouchers)); });
    expect(dialog.queryByRole('button', { name: 'تازه‌سازی کدها' })).not.toBeInTheDocument();

    const all = dialog.getByRole('tab', { name: 'همه' });
    const rides = dialog.getByRole('tab', { name: 'سفر' });
    expect(all).toHaveAttribute('aria-selected', 'true');
    expect(rides.firstElementChild).toHaveAttribute('src', vouchers.categories[1]?.selected_icon);
    expect(dialog.getAllByRole('article')).toHaveLength(2);
    await user.click(all);
    await user.keyboard('{ArrowLeft}');
    expect(rides).toHaveFocus();
    expect(rides).toHaveAttribute('aria-selected', 'true');
    expect(dialog.queryByText('تخفیف سفارش غذا')).toBeNull();

    const card = dialog.getByRole('article');
    expect(within(card).getByRole('heading', { name: 'تخفیف سفر شهری' })).toBeVisible();
    expect(within(card).getByText('ویژهٔ این حساب')).toBeVisible();
    expect(within(card).getByText('اسنپ خودرو')).toBeVisible();
    expect(card.querySelector('img')).toHaveAttribute('src', vouchers.vouchers[0]?.venture_icon);
    expect(within(card).getByText('۲ بار استفاده')).toBeVisible();
    expect(within(card).getByText('۲۰٬۰۰۰ تومان')).toBeVisible();
    await user.click(within(card).getByRole('button', { name: fa.vouchers.copyCode }));
    expect(copy).toHaveBeenCalledWith('RIDE-20000');
    copy.mockRestore();

    await user.click(dialog.getByRole('tab', { name: 'غذا' }));
    expect(dialog.getByRole('heading', { name: 'تخفیف سفارش غذا' })).toBeVisible();
    expect(dialog.getByText('۰ بار استفاده')).toBeVisible();
    await user.keyboard('{Escape}');
    expect(trigger).toHaveFocus();
  });

  it('displays the credential error and bypasses cache on retry', async () => {
    fetchMock
      .mockResolvedValueOnce(list([session]))
      .mockResolvedValueOnce(json({ error: { code: 'SESSION_CREDENTIALS_INVALID' } }, 409))
      .mockResolvedValueOnce(json({ categories: [], vouchers: [] }));
    const user = userEvent.setup();
    openApp('/', true);

    await user.click(await screen.findByRole('button', { name: fa.vouchers.title }));
    const dialog = within(screen.getByRole('dialog', { name: fa.vouchers.title }));
    expect(await dialog.findByRole('alert')).toHaveTextContent(fa.errors.SESSION_CREDENTIALS_INVALID);
    await user.click(dialog.getByRole('button', { name: fa.common.retry }));
    expect(await dialog.findByText(fa.vouchers.empty)).toBeVisible();
    expect(fetchMock.mock.calls[2]?.[0]).toBe(`${api}/sessions/${session.id}/vouchers?refresh=true`);
  });
});

describe('admin settings', () => {
  it('loads, validates, saves and clears the app support destination', async () => {
    fetchMock
      .mockResolvedValueOnce(json({ support_url: 'https://support.example.test/help' }))
      .mockResolvedValueOnce(json({ error: { code: 'INVALID_REQUEST' } }, 422))
      .mockResolvedValueOnce(json({ support_url: 'https://t.me/support_team' }))
      .mockResolvedValueOnce(json({ support_url: null }));
    const user = userEvent.setup();
    openApp('/settings', true);

    expect(screen.getByRole('heading', { name: fa.settings.title })).toBeVisible();
    expect(screen.getByRole('heading', { name: fa.password.title })).toBeVisible();
    const input = await screen.findByLabelText(fa.settings.supportUrl);
    const save = screen.getByRole('button', { name: fa.settings.supportSave });
    expect(input).toHaveValue('https://support.example.test/help');
    await user.clear(input);
    await user.type(input, 'invalid-link');
    await user.click(save);
    expect(await screen.findByRole('alert')).toHaveTextContent(fa.settings.supportInvalid);
    expect(input).toHaveAttribute('aria-invalid', 'true');

    await user.clear(input);
    await user.type(input, '@support_team');
    await user.click(save);
    expect(await screen.findByRole('status')).toHaveTextContent(fa.settings.supportSaved);
    expect(input).toHaveValue('https://t.me/support_team');
    await user.clear(input);
    await user.click(save);
    expect(await screen.findByRole('status')).toHaveTextContent(fa.settings.supportRemoved);

    const requests = fetchMock.mock.calls;
    expect(requests.map(([url]) => url)).toEqual(Array(4).fill(`${api}/settings`));
    expect(new Headers(requests[0]?.[1]?.headers).get('Authorization')).toBe('Bearer test-admin-token');
    expect(requests[2]?.[1]?.method).toBe('PATCH');
    expect(JSON.parse(String(requests[2]?.[1]?.body))).toEqual({ support_url: '@support_team' });
    expect(JSON.parse(String(requests[3]?.[1]?.body))).toEqual({ support_url: null });
  });

  it('validates confirmation, reports a wrong current password, and clears fields on success', async () => {
    fetchMock
      .mockResolvedValueOnce(list([]))
      .mockResolvedValueOnce(json({ support_url: null }))
      .mockResolvedValueOnce(json({ error: { code: 'INVALID_CURRENT_PASSWORD' } }, 403))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const user = userEvent.setup();
    openApp('/', true);
    await user.click(screen.getByRole('link', { name: fa.settings.title }));
    const current = screen.getByLabelText(fa.password.current);
    const next = screen.getByLabelText(fa.password.new);
    const confirm = screen.getByLabelText(fa.password.confirm);
    const save = screen.getByRole('button', { name: fa.password.submit });
    await user.type(current, 'wrong-test-password');
    await user.type(next, 'new-test-password');
    await user.type(confirm, 'another-test-password');
    await user.click(save);
    expect(screen.getByRole('alert')).toHaveTextContent(fa.password.mismatch);
    expect(confirm).toHaveAttribute('aria-invalid', 'true');
    expect(fetchMock).toHaveBeenCalledTimes(2);

    await user.clear(confirm);
    await user.type(confirm, 'new-test-password');
    await user.click(save);
    expect(await screen.findByRole('alert')).toHaveTextContent(fa.errors.INVALID_CURRENT_PASSWORD);
    expect(current).toHaveAttribute('aria-invalid', 'true');
    await user.clear(current);
    await user.type(current, 'current-test-password');
    await user.click(save);
    expect(await screen.findByRole('status')).toHaveTextContent(fa.password.success);
    expect(current).toHaveValue('');
    expect(next).toHaveValue('');
    expect(confirm).toHaveValue('');

    const request = fetchMock.mock.calls[3];
    expect(request?.[0]).toBe(`${api}/password`);
    expect(request?.[1]?.method).toBe('PATCH');
    expect(new Headers(request?.[1]?.headers).get('Authorization')).toBe('Bearer test-admin-token');
    expect(JSON.parse(String(request?.[1]?.body))).toEqual({
      current_password: 'current-test-password', new_password: 'new-test-password',
    });
  });
});

describe('session creation', () => {
  it('normalizes the phone, retries a temporary upstream failure, and displays the issued code', async () => {
    vi.useFakeTimers();
    fetchMock
      .mockResolvedValueOnce(json(start))
      .mockResolvedValueOnce(json({ error: { code: 'RATE_LIMITED' } }, 429, { 'Retry-After': '4' }))
      .mockResolvedValueOnce(json({ status: 'pending', session: null }))
      .mockResolvedValueOnce(json({ status: 'completed', session }));
    openApp('/sessions/new', true);

    await enterPhone('+۹۸ ۹۱۲ ۳۴۵ ۶۷۸۹');
    expect(screen.getByText(start.recipient)).toBeVisible();
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`${api}/sessions/otp/start`);
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe('{"phone_number":"09123456789"}');

    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(screen.getByText(fa.create.reconnecting)).toBeVisible();
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`${api}/sessions/otp/login-1/poll`);

    await act(async () => { await vi.advanceTimersByTimeAsync(3999); });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(screen.getByText(fa.create.waiting)).toBeVisible();

    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(screen.getByRole('heading', { name: fa.create.complete })).toBeVisible();
    expect(screen.getByText(session.code)).toBeVisible();
  });

  it('shows expiry and returns to the same phone for a fresh request', async () => {
    vi.useFakeTimers();
    fetchMock.mockResolvedValueOnce(json({ ...start, expires_in: 2 }));
    openApp('/sessions/new', true);

    await enterPhone('09123456789');
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getByRole('alert')).toHaveTextContent(fa.errors.OTP_EXPIRED);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: fa.common.retry }));
    expect(screen.getByRole('textbox', { name: fa.common.phone })).toHaveValue('09123456789');
  });
});
