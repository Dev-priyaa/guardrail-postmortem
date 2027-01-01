import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { ApiError } from "../api";
import { statusLabel, statusTone } from "../lib/format";

export function ErrorPanel({
  error,
  title = "Request failed",
  onRetry,
}: {
  error: unknown;
  title?: string;
  onRetry?: () => void;
}) {
  const apiError = error instanceof ApiError ? error : null;
  const message = apiError?.message ?? (error instanceof Error ? error.message : String(error));
  const code = apiError?.code ?? "ERROR";
  const details = apiError?.details ?? [];
  return (
    <section className="error-panel" role="alert">
      <h2>{title}</h2>
      <p>
        <span className="code-label">{code}</span> {message}
      </p>
      {code === "NETWORK_ERROR" ? (
        <p className="muted">
          The interface never fabricates data. Start the local API and retry this view.
        </p>
      ) : null}
      {details.length > 0 ? (
        <ul>
          {details.map((detail) => (
            <li key={`${detail.field}-${detail.message}`}>
              <code>{detail.field}</code>: {detail.message}
            </li>
          ))}
        </ul>
      ) : null}
      {onRetry ? (
        <button type="button" className="button secondary" onClick={onRetry}>
          Retry
        </button>
      ) : null}
    </section>
  );
}

export function LoadingPanel({ label = "Loading local data..." }: { label?: string }) {
  return (
    <p className="loading-panel" role="status" aria-live="polite">
      {label}
    </p>
  );
}

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const tone = statusTone(status);
  const text = label ?? statusLabel(status);
  const icon = tone === "ok" ? "check" : tone === "bad" ? "x" : tone === "warn" ? "!" : "dot";
  return (
    <span className={`status-badge tone-${tone}`}>
      <span className="status-icon" aria-hidden="true">
        {icon === "check" ? "✓" : icon === "x" ? "✕" : icon === "!" ? "!" : "•"}
      </span>
      {text}
    </span>
  );
}

export function CopyButton({ value, label = "Copy ID" }: { value: string; label?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") {
      return;
    }
    const timer = window.setTimeout(() => setState("idle"), 1800);
    return () => window.clearTimeout(timer);
  }, [state]);
  async function handleCopy() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
        setState("copied");
      } else {
        setState("failed");
      }
    } catch {
      setState("failed");
    }
  }
  return (
    <span className="copy-wrap">
      <button type="button" className="button small" onClick={handleCopy} aria-label={`${label}: ${value}`}>
        {state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : label}
      </button>
      <span role="status" aria-live="polite" className="sr-only">
        {state === "copied" ? "Copied to clipboard" : state === "failed" ? "Copy failed" : ""}
      </span>
    </span>
  );
}

export function JsonBlock({ value, label }: { value: unknown; label?: string }) {
  return (
    <pre className="json-block" aria-label={label}>
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty-state">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

export interface TabItem {
  id: string;
  label: string;
}

export function Tabs({
  tabs,
  active,
  onChange,
  label,
  children,
}: {
  tabs: TabItem[];
  active: string;
  onChange: (id: string) => void;
  label: string;
  children: ReactNode;
}) {
  const baseId = useId();
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const activeIndex = Math.max(
    0,
    tabs.findIndex((tab) => tab.id === active),
  );
  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let nextIndex = index;
    if (event.key === "ArrowRight") {
      nextIndex = (index + 1) % tabs.length;
    } else if (event.key === "ArrowLeft") {
      nextIndex = (index - 1 + tabs.length) % tabs.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = tabs.length - 1;
    } else {
      return;
    }
    event.preventDefault();
    const next = tabs[nextIndex];
    if (next) {
      onChange(next.id);
      refs.current[nextIndex]?.focus();
    }
  }
  const current = tabs[activeIndex] ?? tabs[0];
  return (
    <div className="tabs">
      <div className="tab-list" role="tablist" aria-label={label}>
        {tabs.map((tab, index) => {
          const selected = tab.id === current?.id;
          return (
            <button
              key={tab.id}
              ref={(element) => {
                refs.current[index] = element;
              }}
              type="button"
              role="tab"
              id={`${baseId}-tab-${tab.id}`}
              aria-selected={selected}
              aria-controls={`${baseId}-panel-${tab.id}`}
              tabIndex={selected ? 0 : -1}
              className={selected ? "tab selected" : "tab"}
              onClick={() => onChange(tab.id)}
              onKeyDown={(event) => handleKeyDown(event, index)}
            >
              {tab.label}
            </button>
          );
        })}
      </div>
      <div
        role="tabpanel"
        id={`${baseId}-panel-${current?.id ?? ""}`}
        aria-labelledby={`${baseId}-tab-${current?.id ?? ""}`}
        className="tab-panel"
        tabIndex={0}
      >
        {children}
      </div>
    </div>
  );
}
