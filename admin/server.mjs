// @ts-check

import { createHash } from 'node:crypto';
import { readFile, readdir } from 'node:fs/promises';
import { createServer } from 'node:http';
import { extname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { brotliCompressSync, constants, gzipSync } from 'node:zlib';

/** @typedef {{type: string, cache: string, etag: string, representations: {identity: Buffer, br?: Buffer, gzip?: Buffer}}} Asset */
/** @typedef {'br' | 'gzip'} Compression */

/** @param {string} name @param {number} fallback */
function loadPort(name, fallback) {
  const value = process.env[name];
  if (!value) return fallback;
  const port = Number(value);
  if (!/^\d{1,5}$/.test(value) || port < 1 || port > 65535) {
    throw new Error(`${name} must be a valid TCP port`);
  }
  return port;
}

/** @param {string | undefined} value */
function loadApiOrigin(value) {
  if (!value) return '';
  const hint = 'ADMIN_API_ORIGIN must be an HTTP or HTTPS origin, optionally ending in /api';
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error(hint);
  }
  if (
    !['http:', 'https:'].includes(url.protocol) ||
    !/^[\w.:[\]-]+$/.test(url.hostname) ||
    url.username || url.password ||
    !['/', '/api', '/api/'].includes(url.pathname) ||
    url.search || url.hash
  ) {
    throw new Error(hint);
  }
  return url.origin;
}

const apiOrigin = loadApiOrigin(process.env.ADMIN_API_ORIGIN);
const apiPort = loadPort('ADMIN_API_PORT', 18000);
const httpPort = loadPort('ADMIN_HTTP_PORT', 8080);
const contentTypes = new Map([
  ['.css', 'text/css; charset=utf-8'], ['.html', 'text/html; charset=utf-8'], ['.js', 'text/javascript; charset=utf-8'],
  ['.png', 'image/png'], ['.svg', 'image/svg+xml'], ['.txt', 'text/plain; charset=utf-8'], ['.woff2', 'font/woff2'],
]);

/** @param {Buffer} content @param {string} type @param {string} cache @returns {Asset} */
function encodeAsset(content, type, cache) {
  /** @type {Asset['representations']} */
  const representations = { identity: content };
  if (content.length >= 512 && (type.startsWith('text/') || type === 'image/svg+xml')) {
    representations.br = brotliCompressSync(content, { params: { [constants.BROTLI_PARAM_QUALITY]: 5 } });
    representations.gzip = gzipSync(content);
  }
  const tag = createHash('sha256').update(content).digest('base64url');
  return { type, cache, representations, etag: `W/"${tag}"` };
}

/** @param {string} directory @returns {Promise<[string, Asset][]>} */
async function readAssets(directory, prefix = '') {
  const entries = await readdir(directory, { withFileTypes: true });
  const assets = await Promise.all(entries.map(async (entry) => {
    const filename = join(directory, entry.name);
    const path = `${prefix}/${entry.name}`;
    if (entry.isDirectory()) return readAssets(filename, path);
    if (!entry.isFile()) return [];
    const type = contentTypes.get(extname(path)) ?? 'application/octet-stream';
    const cache = path.startsWith('/assets/') ? 'public, max-age=31536000, immutable' : 'no-cache';
    /** @type {[string, Asset]} */
    const asset = [path, encodeAsset(await readFile(filename), type, cache)];
    return [asset];
  }));
  return assets.flat();
}

const dist = fileURLToPath(new URL('./dist/', import.meta.url));
const manifest = new Map(await readAssets(dist));
const template = await readFile(join(dist, 'index.html'), 'utf8');
const runtimeMeta = `<meta name="bridge-api-port" content="${apiPort}">`
  + (apiOrigin ? `<meta name="bridge-api-origin" content="${apiOrigin}">` : '');
const index = encodeAsset(Buffer.from(template.replace('</head>', `${runtimeMeta}</head>`)), 'text/html; charset=utf-8', 'no-cache');
manifest.set('/index.html', index);

/** @param {Asset} asset @returns {Compression | 'identity'} */
function chooseRepresentation(asset, acceptEncoding = '') {
  const requested = new Map(acceptEncoding.split(',').map((part) => {
    const [name, ...parameters] = part.trim().toLowerCase().split(';');
    const quality = parameters.find((parameter) => parameter.trim().startsWith('q='));
    return [name, quality ? Number(quality.trim().slice(2)) || 0 : 1];
  }));
  /** @param {Compression} name */
  const quality = (name) => requested.get(name) ?? requested.get('*') ?? 0;
  /** @type {Compression[]} */
  const supported = ['br', 'gzip'];
  const choices = supported.filter((name) => asset.representations[name] && quality(name) > 0);
  return choices.sort((first, second) => quality(second) - quality(first))[0] ?? 'identity';
}

/** @param {import('node:http').ServerResponse} response @param {number} code @param {string} body */
function status(response, code, body, head = false) {
  response.writeHead(code, { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' });
  response.end(head ? undefined : body);
}

const server = createServer((request, response) => {
  const head = request.method === 'HEAD';
  if (request.method !== 'GET' && !head) {
    response.setHeader('Allow', 'GET, HEAD');
    status(response, 405, 'Method not allowed\n');
    return;
  }

  let path;
  try {
    path = decodeURIComponent(new URL(request.url ?? '/', 'http://localhost').pathname);
  } catch {
    status(response, 400, 'Bad request\n', head);
    return;
  }
  if (path === '/healthz') {
    status(response, 200, 'ok\n', head);
    return;
  }

  const spaRoute = !extname(path) && !/^\/(api|assets|licenses)(\/|$)/.test(path);
  const asset = manifest.get(path) ?? (spaRoute ? index : undefined);
  if (!asset) {
    status(response, 404, 'Not found\n', head);
    return;
  }

  const connect = apiOrigin || `'self' http://*:${apiPort}`;
  response.setHeader('Content-Security-Policy', `default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: https:; connect-src ${connect}; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`);
  response.setHeader('X-Content-Type-Options', 'nosniff');
  response.setHeader('Referrer-Policy', 'no-referrer');
  response.setHeader('Content-Type', asset.type);
  response.setHeader('Cache-Control', asset.cache);
  response.setHeader('ETag', asset.etag);
  if (asset.representations.gzip || asset.representations.br) response.setHeader('Vary', 'Accept-Encoding');

  const validators = request.headers['if-none-match']?.split(',').map((item) => item.trim().replace(/^W\//, ''));
  if (validators?.includes('*') || validators?.includes(asset.etag.slice(2))) {
    response.writeHead(304).end();
    return;
  }

  const encoding = chooseRepresentation(asset, request.headers['accept-encoding']);
  const body = asset.representations[encoding] ?? asset.representations.identity;
  if (encoding !== 'identity') response.setHeader('Content-Encoding', encoding);
  response.setHeader('Content-Length', body.length);
  response.writeHead(200).end(head ? undefined : body);
});

server.listen(httpPort, '0.0.0.0', () => {
  process.stdout.write(`${JSON.stringify({ level: 'info', event: 'admin_panel_listening', port: httpPort })}\n`);
});
