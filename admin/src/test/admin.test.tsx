import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AccountSession } from '../api/admin';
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
  code_expires_at: '2099-11-24T09:05:00Z',
} satisfies AccountSession;

const start = { login_id: 'login-1', recipient: '*780*1551*1514033#', expires_in: 30, poll_interval: 3 };
const fetchMock = vi.fn<typeof fetch>();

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

    await user.type(await screen.findByRole('textbox', { name: fa.login.username }), 'admin');
    await user.type(screen.getByLabelText(fa.login.password), 'test-password');
    await user.click(screen.getByRole('button', { name: fa.login.submit }));
    expect(await screen.findByRole('alert')).toHaveTextContent(fa.errors.INVALID_CREDENTIALS);

    await user.click(screen.getByRole('button', { name: fa.login.submit }));
    expect(await screen.findByRole('heading', { name: fa.sessions.emptyTitle })).toBeVisible();
    const request = fetchMock.mock.calls[2];
    expect(request?.[0]).toBe('/api/admin/sessions?limit=10&offset=0');
    expect(new Headers(request?.[1]?.headers).get('Authorization')).toBe('Bearer test-admin-token');
  });

  it('discards the browser session when the API rejects the token', async () => {
    fetchMock.mockResolvedValueOnce(json({ error: { code: 'INVALID_ADMIN_TOKEN' } }, 401));
    openApp('/', true);

    expect(await screen.findByRole('heading', { name: fa.login.title })).toBeVisible();
    expect(sessionStorage.getItem('snapp-bridge.admin')).toBeNull();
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
    expect(fetchMock.mock.calls[2]?.[0]).toBe(`/api/admin/sessions/${session.id}/regenerate-code`);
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

  it('shows an expired code alongside an active session and confirms removal', async () => {
    const expired = { ...session, code_expires_at: '2020-11-24T09:05:00Z' };
    fetchMock
      .mockResolvedValueOnce(list([expired]))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(list([]));
    const user = userEvent.setup();
    openApp('/', true);

    expect(await screen.findByText(fa.sessions.codeExpired)).toBeVisible();
    expect(screen.getByText(fa.sessions.active)).toBeVisible();
    expect(screen.getByRole('button', { name: fa.sessions.codeExpiredAction })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: fa.actions.delete.title }));
    const confirmation = await screen.findByRole('dialog', { name: fa.actions.delete.title });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await user.click(within(confirmation).getByRole('button', { name: fa.common.confirm }));

    expect(await screen.findByText(fa.actions.delete.success)).toBeVisible();
    expect(await screen.findByRole('heading', { name: fa.sessions.emptyTitle })).toBeVisible();
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`/api/admin/sessions/${session.id}`);
    expect(fetchMock.mock.calls[1]?.[1]?.method).toBe('DELETE');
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
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/admin/sessions/otp/start');
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe('{"phone_number":"09123456789"}');

    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(screen.getByText(fa.create.reconnecting)).toBeVisible();
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/admin/sessions/otp/login-1/poll');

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
