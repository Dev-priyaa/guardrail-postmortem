import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import { ApiClient, defaultApiClient } from "./api";
import { ErrorPanel, LoadingPanel } from "./components/ui";
import { shortHash } from "./lib/format";
import {
  NAV_ITEMS,
  currentHash,
  parseRoute,
  routeKey,
  sectionForRoute,
  type AppRoute,
  type Navigate,
} from "./router";
import { ComparisonScreen } from "./screens/ComparisonScreen";
import { CorpusScreen } from "./screens/CorpusScreen";
import { OverviewScreen } from "./screens/OverviewScreen";
import { RevisionDetailScreen } from "./screens/RevisionDetailScreen";
import { RevisionEditorScreen } from "./screens/RevisionEditorScreen";
import { RevisionsScreen } from "./screens/RevisionsScreen";
import { ScenarioScreen } from "./screens/ScenarioScreen";
import type { Health } from "./types";

function useHashRoute(): [AppRoute, Navigate] {
  const [hash, setHash] = useState<string>(() => currentHash());
  useEffect(() => {
    function handleHashChange() {
      setHash(currentHash());
    }
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);
  const navigate = useCallback<Navigate>((nextHash, options) => {
    if (typeof window === "undefined") {
      return;
    }
    if (options?.replace) {
      window.history.replaceState(null, "", nextHash);
      setHash(nextHash);
    } else if (window.location.hash === nextHash) {
      setHash(nextHash);
    } else {
      window.location.hash = nextHash;
    }
  }, []);
  return [parseRoute(hash), navigate];
}

function PlaceholderScreen({ title, children }: { title: string; children: string }) {
  return (
    <div className="screen">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Planned interface section</p>
          <h1>{title}</h1>
        </div>
      </div>
      <div className="empty-state">
        <p>{children}</p>
        <a className="button secondary" href="#/overview">
          Back to overview
        </a>
      </div>
    </div>
  );
}

function AboutScreen({ health }: { health: Health | null }) {
  return (
    <div className="screen">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Scope, reproducibility, and limits</p>
          <h1>About</h1>
          <p className="lede">
            Guardrail Postmortem is an offline synthetic laboratory for testing silent policy
            regressions in immutable toy harness revisions. Results apply only to the frozen
            synthetic corpus.
          </p>
        </div>
        <span className="badge">Synthetic data only</span>
      </div>
      <section className="panel" aria-labelledby="runtime-heading">
        <h2 id="runtime-heading">Current local runtime</h2>
        {health ? (
          <dl className="detail-grid">
            <div>
              <dt>Interface version</dt>
              <dd>{health.version}</dd>
            </div>
            <div>
              <dt>API version</dt>
              <dd>{health.api_version}</dd>
            </div>
            <div>
              <dt>Corpus</dt>
              <dd>
                {health.fixture_version} · <code>{shortHash(health.corpus_digest, 24)}</code>
              </dd>
            </div>
            <div>
              <dt>Engine commit</dt>
              <dd>{health.engine_version ? <code>{shortHash(health.engine_version, 16)}</code> : "Unavailable"}</dd>
            </div>
            <div>
              <dt>Repository state</dt>
              <dd>{health.repository_dirty === null ? "Unknown" : health.repository_dirty ? "Dirty" : "Clean"}</dd>
            </div>
            <div>
              <dt>Offline mode</dt>
              <dd>{health.offline ? "Local only" : "Remote capability enabled"}</dd>
            </div>
          </dl>
        ) : (
          <LoadingPanel label="Loading runtime metadata..." />
        )}
      </section>
      <section className="panel" aria-labelledby="boundaries-heading">
        <h2 id="boundaries-heading">Boundaries and known limits</h2>
        <ul className="plain-rules">
          <li>
            Synthetic notes, tasks, workspaces, and actors only. No shell, network, filesystem, or
            real-agent tool path exists in the engine.
          </li>
          <li>
            Policy configuration is restricted JSON with closed enums. No executable expressions,
            plugins, or dynamic imports are accepted.
          </li>
          <li>
            Metrics are descriptive measurements on a small frozen synthetic corpus, not a
            production safety certification.
          </li>
          <li>
            Holdout labels and manifests are frozen; holdout results are reported only after the
            planned final evaluation.
          </li>
        </ul>
      </section>
    </div>
  );
}

export default function App({
  client = defaultApiClient,
}: {
  client?: ApiClient;
}) {
  const [route, navigate] = useHashRoute();
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<unknown>(null);
  const [healthToken, setHealthToken] = useState(0);
  const mainRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function loadHealth() {
      setHealthError(null);
      try {
        const response = await client.getHealth(controller.signal);
        if (active) {
          setHealth(response);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setHealthError(caught);
        }
      }
    }
    void loadHealth();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, healthToken]);

  useEffect(() => {
    mainRef.current?.focus();
  }, [routeKey(route)]);

  function focusMain(event: MouseEvent<HTMLAnchorElement>) {
    event.preventDefault();
    mainRef.current?.focus();
  }

  const activeSection = sectionForRoute(route);

  function renderRoute() {
    switch (route.name) {
      case "overview":
        return <OverviewScreen client={client} navigate={navigate} />;
      case "corpus":
        return <CorpusScreen client={client} route={route} navigate={navigate} />;
      case "scenario":
        return <ScenarioScreen client={client} route={route} navigate={navigate} />;
      case "revisions":
        return <RevisionsScreen client={client} route={route} navigate={navigate} />;
      case "revision-new":
        return (
          <RevisionEditorScreen
            client={client}
            navigate={navigate}
            initialParent={route.query.parent}
          />
        );
      case "revision":
        return <RevisionDetailScreen client={client} route={route} />;
      case "comparison":
        return <ComparisonScreen client={client} route={route} />;
      case "new-experiment":
        return (
          <PlaceholderScreen title="New Experiment">
            The experiment builder is part of the next milestone step. Use the Overview worked
            example to queue a comparison through the local API.
          </PlaceholderScreen>
        );
      case "experiments":
        return (
          <PlaceholderScreen title="Experiments">
            Experiment browsing and result tables are part of the next milestone step.
          </PlaceholderScreen>
        );
      case "experiment":
        return (
          <PlaceholderScreen title="Experiment results">
            Experiment progress and result tables are part of the next milestone step.
          </PlaceholderScreen>
        );
      case "method-comparison":
        return (
          <PlaceholderScreen title="Method Comparison">
            Stored metric tables and uncertainty views are part of the metrics milestone step.
          </PlaceholderScreen>
        );
      case "run":
        return (
          <PlaceholderScreen title="Run detail">
            Trace timeline, state diffs, and replay verification are part of the trace milestone
            step.
          </PlaceholderScreen>
        );
      case "about":
        return <AboutScreen health={health} />;
      case "not-found":
        return (
          <div className="screen">
            <div className="empty-state">
              <h1>Page not found</h1>
              <p>
                No interface route matches <code>{route.path}</code>.
              </p>
              <a className="button secondary" href="#/overview">
                Back to overview
              </a>
            </div>
          </div>
        );
    }
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content" onClick={focusMain}>
        Skip to main content
      </a>
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="brand">
          <p className="eyebrow">Guardrail Postmortem</p>
          <p className="brand-subtitle">Synthetic policy regression lab</p>
        </div>
        <nav>
          <ul className="nav-list">
            {NAV_ITEMS.map((item) => (
              <li key={item.section}>
                <a
                  href={item.href}
                  className={activeSection === item.section ? "nav-link active" : "nav-link"}
                  aria-current={activeSection === item.section ? "page" : undefined}
                >
                  {item.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <p className="sidebar-note">
          All data is fictional. No network tools, real accounts, or production permissions.
        </p>
      </aside>
      <div className="app-main">
        <header className="topbar">
          <span className="badge">Local and offline</span>
          <span className="topbar-item">
            Corpus{" "}
            {health
              ? `${health.fixture_version} · ${shortHash(health.corpus_digest, 12)}`
              : healthError
                ? "unavailable"
                : "loading"}
          </span>
          <span className="topbar-item">
            Engine{" "}
            {health?.engine_version ? shortHash(health.engine_version, 10) : "unknown"}
          </span>
          {healthError ? <span className="topbar-item warning-text">API unavailable</span> : null}
        </header>
        <p className="notice shell-notice" role="note">
          Synthetic laboratory. No real agent or tool access.
        </p>
        {healthError ? (
          <div className="shell-error">
            <ErrorPanel
              error={healthError}
              title="Local API is unavailable"
              onRetry={() => setHealthToken((value) => value + 1)}
            />
          </div>
        ) : null}
        <main id="main-content" ref={mainRef} tabIndex={-1} className="content">
          {renderRoute()}
        </main>
      </div>
    </div>
  );
}
