// @vitest-environment node

import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { copyFile, mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, it } from 'vitest';

async function localPort(): Promise<number> {
  const listener = createServer();
  await once(listener.listen(0, '127.0.0.1'), 'listening');
  const address = listener.address();
  const closed = once(listener, 'close');
  listener.close();
  await closed;
  if (address === null || typeof address === 'string') throw new Error('Cannot reserve a TCP port');
  return address.port;
}

async function runtimeConfig(apiOrigin: string) {
  const directory = await mkdtemp(join(tmpdir(), 'bridge-admin-config-'));
  try {
    const script = join(directory, 'server.mjs');
    const dist = join(directory, 'dist');
    const port = await localPort();
    await mkdir(dist);
    await Promise.all([
      copyFile(new URL('../../server.mjs', import.meta.url), script),
      writeFile(join(dist, 'index.html'), '<html><head></head><body></body></html>'),
    ]);
    const child = spawn(process.execPath, [script], {
      env: { ...process.env, ADMIN_API_ORIGIN: apiOrigin, ADMIN_API_PORT: '', ADMIN_HTTP_PORT: String(port) },
    });
    const closed = once(child, 'close');
    let stderr = '';
    child.stderr.on('data', (chunk: Buffer) => { stderr += chunk.toString(); });
    try {
      await Promise.race([
        once(child.stdout, 'data', { signal: AbortSignal.timeout(2000) }),
        closed.then(() => { throw new Error(stderr || 'The admin server stopped before listening'); }),
      ]);
      const response = await fetch(`http://127.0.0.1:${port}/`, { signal: AbortSignal.timeout(2000) });
      expect(response.ok).toBe(true);
      const csp = response.headers.get('content-security-policy')?.split(';').map((rule) => rule.trim());
      return { html: await response.text(), csp };
    } finally {
      child.kill();
      await closed;
    }
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}

it('permits same-origin HTTPS and the LAN port when the origin is unset', async () => {
  const { html, csp } = await runtimeConfig('');
  expect(html).toContain('<meta name="bridge-api-port" content="18000">');
  expect(html).not.toContain('bridge-api-origin');
  expect(csp).toContain("connect-src 'self' http://*:18000");
  expect(csp).toContain("img-src 'self' data: https:");
});

it.each(['/api', '/api/'])('normalizes runtime API origin shorthand %s', async (path) => {
  const origin = 'https://snapp.melosik.ir';
  const { html, csp } = await runtimeConfig(`${origin}${path}`);
  expect(html).toContain(`<meta name="bridge-api-origin" content="${origin}">`);
  expect(csp).toContain(`connect-src ${origin}`);
});

it('rejects a runtime origin with an unrelated path', async () => {
  await expect(runtimeConfig('https://snapp.melosik.ir/api/admin')).rejects.toThrow('optionally ending in /api');
});
