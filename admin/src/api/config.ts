function meta(name: string): string | undefined {
  return document.querySelector<HTMLMetaElement>(`meta[name="bridge-api-${name}"]`)?.content;
}

export function adminApiUrl(path: string): string {
  const origin = meta('origin') ?? import.meta.env.VITE_API_ORIGIN;
  const url = new URL(origin || `http://${window.location.hostname}`);
  if (!origin) url.port = meta('port') ?? import.meta.env.VITE_API_PORT ?? '18000';
  return `${url.origin}/api/admin${path}`;
}
