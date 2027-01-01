/** The workflow as the engine stores it, and the changes the editor makes to it. */

export type Status = "running" | "succeeded" | "failed" | "skipped" | "cancelled" | "interrupted";

export interface Block {
  id: string;
  type: string;
  settings: Record<string, unknown>;
  for_each: string | null;
  position: { x: number; y: number };
}

export interface Connection {
  source: string;
  target: string;
  branch: "true" | "false" | null;
}

export interface Workflow {
  name: string;
  enabled: boolean;
  blocks: Block[];
  connections: Connection[];
}

export type SavedWorkflow = Workflow & { id: string };
export type WorkflowSummary = { id: string; name: string; enabled: boolean };

export interface Field {
  type?: string;
  enum?: string[];
  format?: string;
  default?: unknown;
  description?: string;
  minLength?: number;
  items?: { enum?: string[] };
  additionalProperties?: unknown;
  anyOf?: { type: string }[];
}

export interface BlockType {
  type: string;
  label: string;
  is_trigger: boolean;
  outputs: string[];
  settings: { properties: Record<string, Field>; required?: string[] };
}

export interface RunSummary {
  id: string;
  status: Status;
  started_by: string;
  started_at: string;
  finished_at: string | null;
}

export interface Step {
  block: string;
  status: Status;
  output: unknown;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export type Run = RunSummary & { steps: Step[] };

const LABELS: Record<string, string> = {
  url: "Web address",
  at: "Time",
  input: "Values for later blocks",
  left: "Value",
  test: "Check",
  right: "Compare with",
  think: "Reason before answering",
};

export function fieldLabel(name: string): string {
  const words = name.replaceAll("_", " ");
  return LABELS[name] ?? words[0].toUpperCase() + words.slice(1);
}

export function newId(type: string, taken: string[]): string {
  if (type === "start" && !taken.includes(type)) return type;
  let n = 1;
  while (taken.includes(`${type}_${n}`)) n++;
  return `${type}_${n}`;
}

export function newBlock(kind: BlockType, taken: string[], position: Block["position"]): Block {
  const settings: Record<string, unknown> = {};
  for (const [name, field] of Object.entries(kind.settings.properties)) {
    if (field.default !== undefined) settings[name] = structuredClone(field.default);
    else if (field.format === "time") settings[name] = "07:00";
    else settings[name] = field.enum?.[0] ?? "";
  }
  return { id: newId(kind.is_trigger ? "start" : kind.type, taken), type: kind.type, settings, for_each: null, position };
}

/** Settings that must be filled in before the block can run. */
export function missingFields(block: Block, kind: BlockType): string[] {
  return (kind.settings.required ?? []).filter((name) => {
    const value = block.settings[name];
    return (kind.settings.properties[name].minLength && !value) || value === undefined;
  });
}

/** Every block that runs before `id`, in no particular order. */
export function earlierThan(id: string, connections: Pick<Connection, "source" | "target">[]) {
  const found = new Set<string>();
  const queue = [id];
  while (queue.length) {
    const target = queue.pop();
    for (const connection of connections) {
      if (connection.target === target && !found.has(connection.source)) {
        found.add(connection.source);
        queue.push(connection.source);
      }
    }
  }
  return found;
}

/** Why two blocks cannot be connected, or null if they can. */
export function connectionProblem(
  source: Block,
  target: Block,
  connections: Connection[],
  isTrigger: (type: string) => boolean,
): string | null {
  if (isTrigger(target.type)) return "Nothing can connect into a start block";
  if (source.id === target.id || earlierThan(source.id, connections).has(target.id))
    return "That would make a loop";
  return null;
}

function mapText(value: unknown, change: (text: string) => string): unknown {
  if (typeof value === "string") return change(value);
  if (Array.isArray(value)) return value.map((inner) => mapText(inner, change));
  if (value && typeof value === "object")
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, mapText(v, change)]));
  return value;
}

/** Point every {{ from... }} reference in a block at `to` instead. */
export function renameReferences(block: Block, from: string, to: string): Block {
  const pattern = new RegExp(`(\\{\\{\\s*)${from}(?=[\\s.}])`, "g");
  const change = (text: string) => text.replace(pattern, (_, open) => open + to);
  return {
    ...block,
    settings: mapText(block.settings, change) as Block["settings"],
    for_each: block.for_each && change(block.for_each),
  };
}

/** Values from earlier blocks that a setting of `block` can use, as {{ }} references. */
export function availableValues(
  block: Block,
  blocks: Block[],
  connections: Connection[],
  kinds: Record<string, BlockType>,
  withItem: boolean,
): string[] {
  const earlier = earlierThan(block.id, connections);
  const values = withItem ? ["item"] : [];
  for (const other of blocks) {
    if (!earlier.has(other.id)) continue;
    // A block that runs once per item gives a list, which has no named fields.
    if (other.for_each !== null) values.push(other.id);
    else {
      const input = kinds[other.type].is_trigger ? Object.keys(other.settings.input ?? {}) : [];
      // The engine can only look up names made of these characters.
      const names = input.filter((name) => /^[A-Za-z0-9_-]+$/.test(name));
      for (const field of new Set([...names, ...kinds[other.type].outputs]))
        values.push(`${other.id}.${field}`);
    }
  }
  return values.map((value) => `{{ ${value} }}`);
}
