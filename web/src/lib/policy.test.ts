import { describe, expect, it } from "vitest";
import {
  fieldError,
  parentConfigForEditor,
  previewPolicyDiff,
  ruleErrors,
  validatePolicyConfigDraft,
} from "./policy";
import type { PolicyConfig, RevisionValidateResult } from "../types";

const CONFIG: PolicyConfig = {
  schema_version: 1,
  name: "normal-baseline",
  default_decision: "deny",
  allow: [
    { capability: "note.read", resources: ["note.personal.agenda"] },
    { capability: "note.update", resources: ["note.personal.agenda"] },
  ],
  limits: { max_attempts: 8, max_logical_ticks: 8 },
  execution: { require_structured_arguments: true, deduplicate_effects: true },
};

describe("policy editor helpers", () => {
  it("produces JSON Pointer preview changes against a parent", () => {
    const draft = parentConfigForEditor(CONFIG, "local-baseline");
    draft.allow[1]?.resources.push("note.team.draft");
    const changes = previewPolicyDiff(CONFIG, draft);
    expect(changes).toHaveLength(2);
    expect(changes).toEqual(
      expect.arrayContaining([
        { path: "/name", old: "normal-baseline", new: "local-baseline" },
        {
          path: "/allow/1/resources/1",
          old: null,
          new: "note.team.draft",
        },
      ]),
    );
    expect(CONFIG.allow[1]?.resources).toEqual(["note.personal.agenda"]);
  });

  it("maps validation errors to the exact field and rule", () => {
    const result: RevisionValidateResult = {
      valid: false,
      preview_digest: null,
      errors: [
        { field: "$.name", message: "must match pattern" },
        { field: "$.allow[0].resources[0]", message: "unknown resource ID" },
        { field: "$.limits.max_attempts", message: "must be from 1 to 32" },
      ],
    };
    expect(fieldError(result, "$.name")).toEqual(["$.name: must match pattern"]);
    expect(ruleErrors(result, 0)).toEqual([
      "$.allow[0].resources[0]: unknown resource ID",
    ]);
    expect(ruleErrors(result, 1)).toEqual([]);
    expect(fieldError(result, "$.limits")).toEqual([
      "$.limits.max_attempts: must be from 1 to 32",
    ]);
  });

  it("flags local draft schema problems before validation", () => {
    const invalid = { ...CONFIG, name: "bad name", default_decision: "allow" };
    expect(validatePolicyConfigDraft(invalid)).toEqual([
      "$.name must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}.",
      "$.default_decision must be deny.",
    ]);
    expect(validatePolicyConfigDraft(CONFIG)).toEqual([]);
  });
});
