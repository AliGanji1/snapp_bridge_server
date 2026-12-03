// @vitest-environment-options { "url": "https://snapp.melosik.ir/" }

import { afterEach, expect, it, vi } from 'vitest';
import { adminApiUrl } from '../api/config';

afterEach(() => vi.unstubAllEnvs());

it('uses same-origin HTTPS even when the static server supplies a LAN port', () => {
  const port = document.createElement('meta');
  port.name = 'bridge-api-port';
  port.content = '18000';
  document.head.append(port);
  try {
    expect(adminApiUrl('/login')).toBe('https://snapp.melosik.ir/api/admin/login');
  } finally {
    port.remove();
  }
});

it('honors an explicit Vite origin and normalizes its API path', () => {
  vi.stubEnv('VITE_API_ORIGIN', 'https://api.example.test:9443/api/');
  expect(adminApiUrl('/login')).toBe('https://api.example.test:9443/api/admin/login');
});
