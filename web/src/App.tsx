export default function App() {
  return (
    <main className="shell">
      <header className="shell-header">
        <div>
          <p className="eyebrow">Guardrail Postmortem</p>
          <h1>Reproducible tests for silent policy regressions</h1>
        </div>
        <span className="badge">Local and offline</span>
      </header>
      <p className="lede">
        Compare immutable toy harness revisions against a frozen synthetic world and an independent
        expected contract. Evidence comes from recorded traces, not task success alone.
      </p>
      <p className="notice" role="note">
        Synthetic laboratory. No real agent or tool access.
      </p>
      <section aria-labelledby="status-heading">
        <h2 id="status-heading">Build status</h2>
        <p>
          The local interface shell is in place. Corpus browsing, revision review, experiments, and
          evidence views arrive in Milestone 5 after the engine and evaluation layers are tested.
        </p>
      </section>
    </main>
  );
}
