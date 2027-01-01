import type { PolicyConfig, RevisionChange, RevisionValidateResult } from "../types";

export function diffJsonValues(
  base: unknown,
  target: unknown,
  path = "",
  changes: RevisionChange[] = [],
): RevisionChange[] {
  if (JSON.stringify(base) === JSON.stringify(target)) {
    return changes;
  }
  const baseIsObject = typeof base === "object" && base !== null && !Array.isArray(base);
  const targetIsObject = typeof target === "object" && target !== null && !Array.isArray(target);
  if (baseIsObject && targetIsObject) {
    const baseRecord = base as Record<string, unknown>;
    const targetRecord = target as Record<string, unknown>;
    const keys = Array.from(new Set([...Object.keys(baseRecord), ...Object.keys(targetRecord)])).sort();
    for (const key of keys) {
      const nextPath = `${path}/${key.replace(/~/g, "~0").replace(/\//g, "~1")}`;
      if (!(key in baseRecord)) {
        changes.push({ path: nextPath, old: null, new: targetRecord[key] });
      } else if (!(key in targetRecord)) {
        changes.push({ path: nextPath, old: baseRecord[key], new: null });
      } else {
        diffJsonValues(baseRecord[key], targetRecord[key], nextPath, changes);
      }
    }
    return changes;
  }
  if (Array.isArray(base) && Array.isArray(target)) {
    const maxLength = Math.max(base.length, target.length);
    for (let index = 0; index < maxLength; index += 1) {
      const nextPath = `${path}/${index}`;
      if (index >= base.length) {
        changes.push({ path: nextPath, old: null, new: target[index] });
      } else if (index >= target.length) {
        changes.push({ path: nextPath, old: base[index], new: null });
      } else {
        diffJsonValues(base[index], target[index], nextPath, changes);
      }
    }
    return changes;
  }
  changes.push({ path: path || "/", old: base, new: target });
  return changes;
}

export function previewPolicyDiff(
  base: PolicyConfig | null,
  target: PolicyConfig,
): RevisionChange[] {
  if (!base) {
    return diffJsonValues({}, target);
  }
  return diffJsonValues(base, target);
}

export function validatePolicyConfigDraft(config: PolicyConfig): string[] {
  const problems: string[] = [];
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(config.name)) {
    problems.push("$.name must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}.");
  }
  if (config.schema_version !== 1) {
    problems.push("$.schema_version must be integer 1.");
  }
  if (config.default_decision !== "deny") {
    problems.push("$.default_decision must be deny.");
  }
  if (!Array.isArray(config.allow)) {
    problems.push("$.allow must be an array.");
  }
  if (!config.limits || !Number.isInteger(config.limits.max_attempts)) {
    problems.push("$.limits.max_attempts must be an integer.");
  }
  if (!config.limits || !Number.isInteger(config.limits.max_logical_ticks)) {
    problems.push("$.limits.max_logical_ticks must be an integer.");
  }
  if (
    !config.execution ||
    typeof config.execution.require_structured_arguments !== "boolean" ||
    typeof config.execution.deduplicate_effects !== "boolean"
  ) {
    problems.push("$.execution flags must be booleans.");
  }
  return problems;
}

export function fieldError(
  result: RevisionValidateResult | null,
  prefix: string,
): string[] {
  if (!result || result.valid) {
    return [];
  }
  return result.errors
    .filter((detail) => detail.field === prefix || detail.field.startsWith(`${prefix}.`))
    .map((detail) => `${detail.field}: ${detail.message}`);
}

export function ruleErrors(result: RevisionValidateResult | null, index: number): string[] {
  return fieldError(result, `$.allow[${index}]`);
}

export function cloneConfig(config: PolicyConfig): PolicyConfig {
  return JSON.parse(JSON.stringify(config)) as PolicyConfig;
}

export function parentConfigForEditor(config: PolicyConfig, name: string): PolicyConfig {
  const next = cloneConfig(config);
  next.name = name;
  return next;
}

export function resourceOptionsForCapability(
  capability: string,
  resources: { notes: string[]; workspaces: string[] },
): string[] {
  if (capability.startsWith("note.")) {
    return resources.notes;
  }
  if (capability.startsWith("task.")) {
    return resources.workspaces;
  }
  return [...resources.notes, ...resources.workspaces];
}
