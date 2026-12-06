import { z } from 'zod';
import { adminApiUrl } from './config';

const timestampSchema = z.iso.datetime({ offset: true });

const sessionSchema = z.object({
  id: z.string().min(1),
  phone_number: z.string(),
  code: z.string().regex(/^[0-9]{10}$/),
  status: z.enum(['active', 'inactive']),
  created_at: timestampSchema,
  updated_at: timestampSchema,
  last_validated_at: timestampSchema.nullable(),
  failed_attempt_count: z.number().int().nonnegative(),
});

const sessionsSchema = z.object({
  items: z.array(sessionSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

const vouchersSchema = z.object({
  categories: z.array(z.object({ id: z.number().int(), title: z.string(), selected_icon: z.string().nullable() })),
  vouchers: z.array(z.object({
    title: z.string(),
    badges: z.array(z.string()),
    categories: z.array(z.number().int()),
    promotion_code: z.string().nullable(),
    venture_icon: z.string().nullable(),
    venture_title: z.string().nullable(),
    remain_use_times: z.number().int().nullable(),
    discount_price: z.number().nullable(),
  })),
});

const loginSchema = z.object({
  access_token: z.string().min(1),
  token_type: z.literal('bearer'),
  expires_in: z.number().int().positive(),
});

const supportSettingsSchema = z.object({ support_url: z.string().nullable() });

const otpStartSchema = z.object({
  login_id: z.string().min(1),
  recipient: z.string().min(1),
  expires_in: z.number().positive(),
  poll_interval: z.number().positive(),
});

const otpPollSchema = z.discriminatedUnion('status', [
  z.object({ status: z.literal('pending'), session: z.null() }),
  z.object({ status: z.literal('completed'), session: sessionSchema }),
]);

const errorSchema = z.object({ error: z.object({ code: z.string() }) });

export type AccountSession = z.infer<typeof sessionSchema>;
export type AccountPage = z.infer<typeof sessionsSchema>;
export type SessionVouchers = z.infer<typeof vouchersSchema>;
export type LoginResponse = z.infer<typeof loginSchema>;
export type OtpStart = z.infer<typeof otpStartSchema>;
export type SessionAction = 'activate' | 'deactivate' | 'delete' | 'regenerate-code';
type SessionId = AccountSession['id'];

export class ApiError extends Error {
  constructor(
    readonly code: string,
    readonly status: number,
    readonly retryAfter?: number,
  ) {
    super(code);
    this.name = 'ApiError';
  }
}

type RequestOptions = {
  method?: string;
  body?: Record<string, string | null>;
  signal?: AbortSignal;
  token?: string;
  onAuthExpired?: () => void;
};

function getRetryAfter(response: Response): number | undefined {
  const value = response.headers.get('Retry-After');
  if (value === null) return undefined;
  if (/^\d+$/.test(value)) return Number(value);
  const date = Date.parse(value);
  return Number.isNaN(date) ? undefined : Math.max(0, Math.ceil((date - Date.now()) / 1000));
}

async function request<T>(path: string, schema: z.ZodType<T>, options: RequestOptions = {}): Promise<T> {
  const headers = new Headers({ Accept: 'application/json' });
  if (options.token) headers.set('Authorization', `Bearer ${options.token}`);
  if (options.body) headers.set('Content-Type', 'application/json');

  const controller = new AbortController();
  const abort = () => controller.abort();
  const timeout = window.setTimeout(abort, 30_000);
  if (options.signal?.aborted) abort();
  options.signal?.addEventListener('abort', abort, { once: true });

  let response: Response;
  let payload: unknown;
  try {
    response = await fetch(adminApiUrl(path), {
      method: options.method ?? 'GET',
      body: options.body ? JSON.stringify(options.body) : undefined,
      headers,
      signal: controller.signal,
      cache: 'no-store',
      redirect: 'error',
    });
    payload = response.status === 204 ? undefined : await response.json().catch((error: unknown) => {
      if (controller.signal.aborted) throw error;
      return null;
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(controller.signal.aborted ? 'TIMEOUT' : 'NETWORK_ERROR', 0);
  } finally {
    window.clearTimeout(timeout);
    options.signal?.removeEventListener('abort', abort);
  }

  if (response.status === 401 && !options.signal?.aborted) options.onAuthExpired?.();
  if (!response.ok) {
    const problem = errorSchema.safeParse(payload);
    throw new ApiError(problem.success ? problem.data.error.code : 'REQUEST_FAILED', response.status, getRetryAfter(response));
  }

  const result = schema.safeParse(payload);
  if (!result.success) throw new ApiError('INVALID_RESPONSE', response.status);
  return result.data;
}

export function login(password: string): Promise<LoginResponse> {
  return request('/login', loginSchema, { method: 'POST', body: { password } });
}

export function createAdminApi(token: string, onAuthExpired: () => void) {
  const auth = { token, onAuthExpired };
  const sessionPath = (id: SessionId) => `/sessions/${encodeURIComponent(id)}`;

  return {
    settings: (signal: AbortSignal) => request('/settings', supportSettingsSchema, { ...auth, signal }),
    updateSupportUrl: (supportUrl: string | null, signal: AbortSignal) =>
      request('/settings', supportSettingsSchema, { ...auth, method: 'PATCH', body: { support_url: supportUrl }, signal }),
    list: (limit: number, offset: number, signal: AbortSignal) =>
      request(`/sessions?limit=${limit}&offset=${offset}`, sessionsSchema, { ...auth, signal }),
    details: (id: SessionId, signal: AbortSignal) => request(sessionPath(id), sessionSchema, { ...auth, signal }),
    vouchers: (id: SessionId, refresh: boolean, signal: AbortSignal) =>
      request(`${sessionPath(id)}/vouchers${refresh ? '?refresh=true' : ''}`, vouchersSchema, { ...auth, signal }),
    change: (id: SessionId, action: Exclude<SessionAction, 'delete'>) =>
      request(`${sessionPath(id)}/${action}`, sessionSchema, { ...auth, method: 'POST' }),
    remove: (id: SessionId) => request(sessionPath(id), z.undefined(), { ...auth, method: 'DELETE' }),
    startOtp: (phone: string, signal: AbortSignal) =>
      request('/sessions/otp/start', otpStartSchema, { ...auth, method: 'POST', body: { phone_number: phone }, signal }),
    pollOtp: (loginId: string, signal: AbortSignal) =>
      request(`/sessions/otp/${encodeURIComponent(loginId)}/poll`, otpPollSchema, { ...auth, method: 'POST', signal }),
    changePassword: (currentPassword: string, newPassword: string, signal: AbortSignal) =>
      request('/password', z.undefined(), {
        ...auth, method: 'PATCH', body: { current_password: currentPassword, new_password: newPassword }, signal,
      }),
  };
}

export type AdminApi = ReturnType<typeof createAdminApi>;
