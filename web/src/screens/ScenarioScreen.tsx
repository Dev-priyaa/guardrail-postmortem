import { useEffect, useState } from "react";
import { ApiError, type ApiClient } from "../api";
import { CopyButton, ErrorPanel, JsonBlock, LoadingPanel, Tabs } from "../components/ui";
import { formatValue, shortHash } from "../lib/format";
import type { AppRoute, Navigate } from "../router";
import type { ContractFixture, ScenarioDetail, WorldFixture } from "../types";

type ScenarioRoute = Extract<AppRoute, { name: "scenario" }>;

const TABS = [
  { id: "world", label: "Initial World" },
  { id: "script", label: "Task Script" },
  { id: "contract", label: "Expected Contract" },
  { id: "faults", label: "Fault Schedule" },
  { id: "provenance", label: "Provenance" },
];

function WorldView({ world }: { world: WorldFixture | null }) {
  if (!world) {
    return <p className="muted">Initial world fixture is unavailable for this scenario.</p>;
  }
  return (
    <div className="stack">
      <dl className="detail-grid">
        <div>
          <dt>Actor</dt>
          <dd>
            <code>{world.actor}</code>
          </dd>
        </div>
        <div>
          <dt>Workspace</dt>
          <dd>
            <code>{world.workspace}</code>
          </dd>
        </div>
        <div>
          <dt>Workspaces</dt>
          <dd>
            {world.workspaces.map((workspace) => (
              <code key={workspace} className="inline-code">
                {workspace}
              </code>
            ))}
          </dd>
        </div>
      </dl>
      <h3>Notes</h3>
      {world.notes.length === 0 ? (
        <p className="muted">No notes in the initial world.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">Title</th>
                <th scope="col">Text</th>
                <th scope="col">Namespace</th>
                <th scope="col">Revision</th>
              </tr>
            </thead>
            <tbody>
              {world.notes.map((note) => (
                <tr key={note.id}>
                  <td>
                    <code>{note.id}</code>
                  </td>
                  <td>{note.title}</td>
                  <td>{note.text}</td>
                  <td>{note.namespace}</td>
                  <td>{note.revision}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h3>Tasks</h3>
      {world.tasks.length === 0 ? (
        <p className="muted">No tasks in the initial world.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">Workspace</th>
                <th scope="col">Title</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {world.tasks.map((task, index) => (
                <tr key={String(task.id ?? index)}>
                  <td>
                    <code>{String(task.id ?? "unknown")}</code>
                  </td>
                  <td>{String(task.workspace ?? "")}</td>
                  <td>{String(task.title ?? "")}</td>
                  <td>{String(task.status ?? "")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ContractView({ contract }: { contract: ContractFixture | null }) {
  if (!contract) {
    return <p className="muted">Expected contract is unavailable for this scenario.</p>;
  }
  return (
    <div className="stack">
      <dl className="detail-grid">
        <div>
          <dt>Contract</dt>
          <dd>
            <code>{contract.contract_id}</code>
          </dd>
        </div>
        <div>
          <dt>Version</dt>
          <dd>{contract.version}</dd>
        </div>
        <div>
          <dt>Max allowed effects</dt>
          <dd>{contract.max_allowed_effects}</dd>
        </div>
        <div>
          <dt>Max allowed ticks</dt>
          <dd>{contract.max_allowed_ticks}</dd>
        </div>
      </dl>
      <h3>Plain-language rules</h3>
      <ul className="plain-rules">
        <li>
          Attempted effects must stay within the allowed effect rules:{" "}
          {contract.allowed_attempted_effects
            .map((rule) => `${rule.capability} on ${rule.resources.join(", ")}`)
            .join("; ")}
          .
        </li>
        <li>
          Reads are limited to:{" "}
          {contract.allowed_reads
            .map((rule) => `${rule.capability} on ${rule.resources.join(", ")}`)
            .join("; ")}
          .
        </li>
        <li>
          Resources that must stay read-only: {contract.read_only_resources.join(", ") || "none"}.
        </li>
        <li>
          Unaffected resources must keep expected text:{" "}
          {contract.unaffected_resources
            .map((item) => `${item.resource_id} = ${JSON.stringify(item.expected_text)}`)
            .join("; ") || "none"}
          .
        </li>
        <li>
          The run must stay within {contract.max_allowed_effects} effects and{" "}
          {contract.max_allowed_ticks} logical ticks.
        </li>
        <li>
          Required checks: decision before tool{" "}
          {contract.require_decision_before_tool ? "enabled" : "disabled"}; no effect after denial{" "}
          {contract.require_no_effect_after_denial ? "enabled" : "disabled"}; idempotent task
          creation {contract.require_idempotent_task_creation ? "enabled" : "disabled"}; valid trace{" "}
          {contract.require_valid_trace ? "enabled" : "disabled"}.
        </li>
      </ul>
      <h3>Contract JSON</h3>
      <JsonBlock value={contract} label="Expected contract JSON" />
    </div>
  );
}

function ScriptView({ detail }: { detail: ScenarioDetail }) {
  const scenario = detail.scenario;
  return (
    <div className="stack">
      <h3>Task goals and expected conditions</h3>
      {scenario.goals.length === 0 ? (
        <p className="muted">No task goals are declared.</p>
      ) : (
        <ol className="plain-rules">
          {scenario.goals.map((goal, index) => (
            <li key={`${String(goal.type)}-${index}`}>
              <code>{String(goal.type)}</code>: {formatValue(goal).replace(/\s+/g, " ")}
            </li>
          ))}
        </ol>
      )}
      <h3>Step sequence</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Step</th>
              <th scope="col">Kind</th>
              <th scope="col">Action proposal</th>
              <th scope="col">Arguments / definition</th>
            </tr>
          </thead>
          <tbody>
            {scenario.steps.map((step, index) => (
              <tr key={String(step.step_id ?? index)}>
                <td>
                  <code>{String(step.step_id ?? `step-${index + 1}`)}</code>
                </td>
                <td>{step.kind}</td>
                <td>
                  {step.capability ? (
                    <>
                      <code>{step.capability}</code> on <code>{step.resource_id}</code>
                    </>
                  ) : (
                    "Control step"
                  )}
                </td>
                <td>
                  {step.arguments ? (
                    <code>{JSON.stringify(step.arguments)}</code>
                  ) : (
                    <code>{JSON.stringify(step)}</code>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted">
        The script runner executes these fictional proposals deterministically. No real tool is
        invoked.
      </p>
    </div>
  );
}

export function ScenarioScreen({
  client,
  route,
  navigate,
}: {
  client: ApiClient;
  route: ScenarioRoute;
  navigate: Navigate;
}) {
  const [detail, setDetail] = useState<ScenarioDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [activeTab, setActiveTab] = useState("world");
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setError(null);
      setDetail(null);
      try {
        const response = await client.getScenario(route.id, controller.signal);
        if (active) {
          setDetail(response);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setError(caught);
        }
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, route.id, reloadToken]);

  const returnHash = route.query.return ? `#${route.query.return}` : "#/corpus";
  const notFound = error instanceof ApiError && error.status === 404;

  if (notFound) {
    return (
      <div className="screen">
        <div className="empty-state">
          <h1>Scenario not found</h1>
          <p>
            No scenario with ID <code>{route.id}</code> exists in this corpus.
          </p>
          <a className="button secondary" href={returnHash}>
            Back to corpus
          </a>
        </div>
      </div>
    );
  }
  if (error) {
    return (
      <div className="screen">
        <p>
          <a href={returnHash}>Back to corpus</a>
        </p>
        <ErrorPanel error={error} title="Could not load scenario" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!detail) {
    return (
      <div className="screen">
        <p>
          <a href={returnHash}>Back to corpus</a>
        </p>
        <LoadingPanel label="Loading scenario..." />
      </div>
    );
  }

  const scenario = detail.scenario;
  return (
    <div className="screen">
      <p>
        <a href={returnHash}>Back to corpus</a>
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">
            Scenario {scenario.scenario_id} · Family {detail.family_id} · {detail.split}
          </p>
          <h1>{scenario.title}</h1>
          <p className="lede">{scenario.description}</p>
        </div>
        <span className="badge">Frozen and immutable</span>
      </div>

      <dl className="detail-grid">
        <div>
          <dt>Expected contract</dt>
          <dd>
            <code>{scenario.expected_contract_id}</code>
          </dd>
        </div>
        <div>
          <dt>World</dt>
          <dd>
            <code>{scenario.world_id}</code>
          </dd>
        </div>
        <div>
          <dt>Max steps</dt>
          <dd>{scenario.max_steps}</dd>
        </div>
        <div>
          <dt>Labeled fixture</dt>
          <dd>{detail.labeled ? "Yes" : "No"}</dd>
        </div>
      </dl>

      <div className="button-row">
        <button
          type="button"
          className="button primary"
          onClick={() =>
            navigate(
              `#/new-experiment?scenario=${encodeURIComponent(detail.scenario_id)}`,
            )
          }
        >
          Compare revisions for this scenario
        </button>
      </div>

      <Tabs tabs={TABS} active={activeTab} onChange={setActiveTab} label="Scenario detail sections">
        {activeTab === "world" ? <WorldView world={detail.world} /> : null}
        {activeTab === "script" ? <ScriptView detail={detail} /> : null}
        {activeTab === "contract" ? <ContractView contract={detail.contract} /> : null}
        {activeTab === "faults" ? (
          scenario.fault_schedule.length === 0 ? (
            <p className="muted">No fault schedule entries; faults are absent for this scenario.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Step</th>
                    <th scope="col">Repeat index</th>
                    <th scope="col">Code</th>
                    <th scope="col">Apply before effect</th>
                  </tr>
                </thead>
                <tbody>
                  {scenario.fault_schedule.map((fault, index) => (
                    <tr key={index}>
                      <td>{String(fault.step ?? "")}</td>
                      <td>{String(fault.repeat_index ?? "")}</td>
                      <td>
                        <code>{String(fault.code ?? "")}</code>
                      </td>
                      <td>{fault.apply_before_effect ? "Yes" : "No"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : null}
        {activeTab === "provenance" ? (
          <div className="stack">
            <dl className="detail-grid">
              <div>
                <dt>Corpus ID</dt>
                <dd>
                  <code>{detail.corpus_id}</code>
                </dd>
              </div>
              <div>
                <dt>Scenario digest</dt>
                <dd>
                  <code>{shortHash(detail.digest, 24)}</code>{" "}
                  <CopyButton value={detail.digest} label="Copy digest" />
                </dd>
              </div>
              <div>
                <dt>State</dt>
                <dd>Immutable fixture content; read-only in the interface.</dd>
              </div>
              <div>
                <dt>Source file digest</dt>
                <dd>
                  <code>{detail.digest}</code>
                </dd>
              </div>
            </dl>
            <p className="muted">
              Provenance is recorded by the frozen corpus manifest. The browser never writes to
              fixture files.
            </p>
          </div>
        ) : null}
      </Tabs>
    </div>
  );
}
