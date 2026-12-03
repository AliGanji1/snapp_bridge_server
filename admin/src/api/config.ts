function meta(name: string): string | undefined {
  return document.querySelector<HTMLMetaElement>(`meta[name="bridge-api-${name}"]`)?.content;
}

export function adminApiUrl(path: string): string {
  const origin = meta('origin') ?? import.meta.env.VITE_API_ORIGIN;
  const apiPath = `/api/admin${path}`;
  if (origin) return `${new URL(origin).origin}${apiPath}`;
  if (window.location.protocol === 'https:') return `${window.location.origin}${apiPath}`;

  const url = new URL(`http://${window.location.hostname}`);
  url.port = meta('port') ?? import.meta.env.VITE_API_PORT ?? '18000';
  return `${url.origin}${apiPath}`;
}
