import { useState } from 'react';
import { AlertCircle, Check, Copy, Link2, LoaderCircle } from 'lucide-react';
import type { ReactNode } from 'react';
import fa from '../locales/fa.json';

export function Brand({ subtitle = false }: { subtitle?: boolean }) {
  return (
    <div className="brand">
      <span className="brand-mark" aria-hidden="true"><Link2 size={23} strokeWidth={2.4} /></span>
      <div><strong>{fa.brand.title}</strong>{subtitle && <span>{fa.brand.subtitle}</span>}</div>
    </div>
  );
}

export function Spinner({ size = 20 }: { size?: number }) {
  return <LoaderCircle size={size} className="spinner" aria-hidden="true" />;
}

export function Loading({ children }: { children: ReactNode }) {
  return <div className="state-panel" role="status"><Spinner size={25} /> <span>{children}</span></div>;
}

export function ErrorNotice({ children }: { children: ReactNode }) {
  return <p className="error-notice" role="alert"><AlertCircle size={19} aria-hidden="true" /><span>{children}</span></p>;
}

export function CopyValue({ value, label, prominent = false }: { value: string; label: string; prominent?: boolean }) {
  const [status, setStatus] = useState<'ready' | 'copied' | 'failed'>('ready');

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setStatus('copied');
    } catch {
      setStatus('failed');
    }
  }

  return (
    <div className={prominent ? 'copy-value copy-value-prominent' : 'copy-value'}>
      <code dir="ltr">{value}</code>
      <button type="button" className="icon-button" aria-label={label} title={label} onClick={() => { void copy(); }}>
        {status === 'copied' ? <Check size={17} aria-hidden="true" /> : <Copy size={17} aria-hidden="true" />}
      </button>
      <span role="status" className={status === 'failed' ? 'copy-feedback' : 'sr-only'}>
        {status === 'copied' && fa.common.copied}
        {status === 'failed' && fa.common.copyFailed}
      </span>
    </div>
  );
}
