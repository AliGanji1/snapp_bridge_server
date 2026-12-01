import { ApiError } from './api/admin';
import fa from './locales/fa.json';

const dateTime = new Intl.DateTimeFormat('fa-IR', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Tehran' });
const numberFormat = new Intl.NumberFormat('fa-IR');
const errorMessages: Readonly<Record<string, string>> = fa.errors;

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError && Object.hasOwn(errorMessages, error.code)) {
    return errorMessages[error.code] ?? fa.errors.REQUEST_FAILED;
  }
  return fa.errors.REQUEST_FAILED;
}

export function formatDate(value: string | null): string {
  const timestamp = value ? Date.parse(value) : Number.NaN;
  return Number.isNaN(timestamp) ? '—' : dateTime.format(timestamp);
}

export function formatNumber(value: number): string {
  return numberFormat.format(value);
}

export function maskPhone(value: string): string {
  if (value.length < 8) return '••••';
  return `${value.slice(0, 4)}••••${value.slice(-3)}`;
}

export function normalizePhone(value: string): string | null {
  const digits = value.trim()
    .replace(/[\u06f0-\u06f9]/g, (digit) => String(digit.charCodeAt(0) - 0x06f0))
    .replace(/[\u0660-\u0669]/g, (digit) => String(digit.charCodeAt(0) - 0x0660))
    .replace(/[\s()-]/g, '');
  const local = digits.replace(/^(\+98|0098|98)(?=9\d{9}$)/, '0');
  return /^09\d{9}$/.test(local) ? local : null;
}
