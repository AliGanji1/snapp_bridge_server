import { useEffect, useLayoutEffect, useRef, useState } from 'react';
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
  return <div className="state-panel appear" role="status"><Spinner size={25} /> <span>{children}</span></div>;
}

export function ErrorNotice({ children }: { children: ReactNode }) {
  return <p className="error-notice appear" role="alert"><AlertCircle size={19} aria-hidden="true" /><span>{children}</span></p>;
}

export function SizeTransition({ children }: { children: ReactNode }) {
  const frame = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const outer = frame.current;
    const inner = content.current;
    if (!outer || !inner || typeof ResizeObserver === 'undefined') return;
    const measure = () => { outer.style.height = `${inner.offsetHeight}px`; };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(inner);
    return () => {
      observer.disconnect();
      outer.style.removeProperty('height');
    };
  }, []);

  return <div ref={frame} className="size-transition"><div ref={content} className="size-transition-content">{children}</div></div>;
}

function copyFromDocument(value: string, trigger: HTMLButtonElement): boolean {
  const focused = document.activeElement;
  const selection = window.getSelection();
  const selectedRange = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
  const input = document.createElement('textarea');
  input.value = value;
  input.readOnly = true;
  input.className = 'clipboard-input';
  input.tabIndex = -1;
  const container = trigger.closest('[role="dialog"]') ?? document.body;
  container.append(input);
  try {
    input.focus({ preventScroll: true });
    input.select();
    input.setSelectionRange(0, value.length);
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    input.remove();
    if (focused instanceof HTMLElement) focused.focus({ preventScroll: true });
    if (selectedRange && selection) {
      selection.removeAllRanges();
      selection.addRange(selectedRange);
    }
  }
}

export function CopyValue({ value, label, prominent = false }: { value: string; label: string; prominent?: boolean }) {
  const [status, setStatus] = useState<'ready' | 'copied' | 'failed'>('ready');

  useEffect(() => {
    if (status === 'ready') return;
    const timer = window.setTimeout(() => setStatus('ready'), 3000);
    return () => window.clearTimeout(timer);
  }, [status]);

  async function copy(trigger: HTMLButtonElement) {
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(value);
        setStatus('copied');
        return;
      } catch {
        // Try the document selection when clipboard permission is unavailable.
      }
    }
    setStatus(copyFromDocument(value, trigger) ? 'copied' : 'failed');
  }

  return (
    <div className={prominent ? 'copy-value copy-value-prominent' : 'copy-value'}>
      <code dir="ltr">{value}</code>
      <button type="button" className="icon-button" aria-label={label} title={label} onClick={(event) => { void copy(event.currentTarget); }}>
        {status === 'copied' ? <Check size={17} aria-hidden="true" /> : <Copy size={17} aria-hidden="true" />}
      </button>
      <span role="status" className={status === 'failed' ? 'copy-feedback appear' : 'sr-only'}>
        {status === 'copied' && fa.common.copied}
        {status === 'failed' && fa.common.copyFailed}
      </span>
    </div>
  );
}
