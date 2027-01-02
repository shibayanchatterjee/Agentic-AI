import { Braces, Plus, X } from "lucide-react";
import { type ReactNode, useId, useRef, useState } from "react";
import { type Field, fieldLabel } from "./model";

const LONG = new Set(["prompt", "instructions", "task", "question"]);

interface FieldProps {
  name: string;
  field: Field;
  value: unknown;
  available: string[];
  onChange: (value: unknown) => void;
}

/** One setting, drawn from the engine's description of it. */
export function SettingField({ name, field, value, available, onChange }: FieldProps) {
  const id = useId();
  const label = fieldLabel(name);
  const row = (control: ReactNode) => (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {control}
      {field.description && <p className="hint">{field.description}</p>}
    </div>
  );

  if (field.type === "boolean")
    return (
      <div className="field">
        <label className="check">
          <input
            type="checkbox"
            checked={Boolean(value)}
            onChange={(event) => onChange(event.target.checked)}
          />
          {label}
        </label>
        {field.description && <p className="hint">{field.description}</p>}
      </div>
    );
  if (field.enum)
    return row(
      <select id={id} value={String(value)} onChange={(event) => onChange(event.target.value)}>
        {field.enum.map((option) => (
          <option key={option}>{option}</option>
        ))}
      </select>,
    );
  if (field.format === "time")
    return row(
      <input
        id={id}
        type="time"
        value={String(value).slice(0, 5)}
        // Clearing the box gives "", which is not a time.
        onChange={(event) => event.target.value && onChange(event.target.value)}
      />,
    );
  if (field.items?.enum) {
    const chosen = value as string[];
    return (
      <fieldset className="field">
        <legend>{label}</legend>
        <div className="days">
          {field.items.enum.map((option) => (
            <label key={option} className="day">
              <input
                type="checkbox"
                checked={chosen.includes(option)}
                // At least one day must stay chosen. Switching the schedule off is separate.
                disabled={chosen.length === 1 && chosen.includes(option)}
                onChange={(event) =>
                  onChange(
                    field.items!.enum!.filter((day) =>
                      day === option ? event.target.checked : chosen.includes(day),
                    ),
                  )
                }
              />
              {option[0].toUpperCase() + option.slice(1)}
            </label>
          ))}
        </div>
      </fieldset>
    );
  }
  if (field.type === "array")
    return row(<ListBox id={id} value={value as string[]} onChange={onChange} />);
  if (field.type === "object")
    return (
      <PairsField
        label={label}
        description={field.description}
        value={value as Record<string, unknown>}
        textOnly={typeof field.additionalProperties === "object"}
        available={name === "input" ? [] : available}
        onChange={onChange}
      />
    );
  if (field.type === undefined && !field.anyOf && name === "body")
    return row(<JsonBox id={id} value={value} available={available} onChange={onChange} />);
  return row(
    <TextBox
      id={id}
      long={LONG.has(name)}
      value={value === null ? "" : typeof value === "string" ? value : JSON.stringify(value)}
      available={available}
      onChange={(text) => onChange(field.anyOf && text === "" ? null : text)}
    />,
  );
}

/** A text box with a menu of the values that earlier blocks provide. */
export function TextBox(props: {
  id?: string;
  label?: string;
  long?: boolean;
  value: string;
  available: string[];
  onChange: (value: string) => void;
}) {
  const { id, label, long, value, available, onChange } = props;
  const box = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const insert = (reference: string) => {
    const start = box.current?.selectionStart ?? value.length;
    const end = box.current?.selectionEnd ?? start;
    onChange(value.slice(0, start) + reference + value.slice(end));
    requestAnimationFrame(() => {
      box.current?.focus();
      box.current?.setSelectionRange(start + reference.length, start + reference.length);
    });
  };
  const shared = {
    id,
    ref: box,
    "aria-label": label,
    value,
    onChange: (event: { target: { value: string } }) => onChange(event.target.value),
  };
  return (
    <div className="text-box">
      {long ? <textarea rows={5} {...shared} /> : <input type="text" {...shared} />}
      {available.length > 0 && (
        <div className="insert">
          <Braces size={14} aria-hidden />
          <select
            aria-label="Insert a value from an earlier block"
            value=""
            onChange={(event) => insert(event.target.value)}
          >
            <option value="" disabled>
              Insert a value
            </option>
            {available.map((reference) => (
              <option key={reference} value={reference}>
                {reference.slice(3, -3)}
              </option>
            ))}
          </select>
        </div>
      )}
    </div>
  );
}

function ListBox(props: { id?: string; value: unknown[]; onChange: (value: string[]) => void }) {
  const [text, setText] = useState(props.value.join("\n"));
  return (
    <textarea
      id={props.id}
      aria-label={props.id ? undefined : "Items"}
      rows={3}
      placeholder="One per line"
      value={text}
      onChange={(event) => {
        setText(event.target.value);
        const lines = event.target.value.split("\n").map((line) => line.trim());
        props.onChange(lines.filter(Boolean));
      }}
    />
  );
}

/** Text that is stored as JSON when it is valid JSON, and as plain text otherwise. */
function JsonBox(props: {
  id?: string;
  value: unknown;
  available: string[];
  onChange: (value: unknown) => void;
}) {
  const { value } = props;
  const [text, setText] = useState(
    value === null ? "" : typeof value === "string" ? value : JSON.stringify(value, null, 2),
  );
  return (
    <TextBox
      id={props.id}
      long
      value={text}
      available={props.available}
      onChange={(next) => {
        setText(next);
        try {
          props.onChange(next.trim() ? JSON.parse(next) : null);
        } catch {
          props.onChange(next);
        }
      }}
    />
  );
}

type PairKind = "text" | "number" | "list" | "other";
interface Pair {
  key: number;
  name: string;
  value: unknown;
  kind: PairKind;
}

function kindOf(value: unknown): PairKind {
  if (typeof value === "string") return "text";
  if (typeof value === "number") return "number";
  if (Array.isArray(value) && value.every((item) => typeof item === "string")) return "list";
  return "other";
}

const EMPTY = { text: "", number: 0, list: [], other: null };

function PairsField(props: {
  label: string;
  description?: string;
  value: Record<string, unknown>;
  textOnly: boolean;
  available: string[];
  onChange: (value: Record<string, unknown>) => void;
}) {
  // Rows are kept here, because two rows can share a name while one is being typed.
  const nextKey = useRef(0);
  const [pairs, setPairs] = useState<Pair[]>(() =>
    Object.entries(props.value).map(([name, value]) => ({
      key: nextKey.current++,
      name,
      value,
      kind: kindOf(value),
    })),
  );
  const update = (next: Pair[]) => {
    setPairs(next);
    props.onChange(Object.fromEntries(next.filter((p) => p.name).map((p) => [p.name, p.value])));
  };
  const change = (key: number, part: Partial<Pair>) =>
    update(pairs.map((pair) => (pair.key === key ? { ...pair, ...part } : pair)));

  return (
    <fieldset className="field">
      <legend>{props.label}</legend>
      {props.description && <p className="hint">{props.description}</p>}
      {pairs.map((pair) => (
        <div className="pair" key={pair.key}>
          <div className="pair-head">
            <input
              type="text"
              aria-label="Name"
              placeholder="Name"
              value={pair.name}
              onChange={(event) =>
                // References can only use these characters.
                change(pair.key, {
                  name: props.textOnly
                    ? event.target.value
                    : event.target.value.replace(/[^A-Za-z0-9_-]/g, "_"),
                })
              }
            />
            {!props.textOnly && (
              <select
                aria-label="Kind of value"
                value={pair.kind}
                onChange={(event) => {
                  const kind = event.target.value as PairKind;
                  change(pair.key, { kind, value: EMPTY[kind] });
                }}
              >
                <option value="text">Text</option>
                <option value="number">Number</option>
                <option value="list">List</option>
                {pair.kind === "other" && <option value="other">JSON</option>}
              </select>
            )}
            <button
              type="button"
              className="icon"
              aria-label={`Remove ${pair.name || "this value"}`}
              onClick={() => update(pairs.filter((other) => other.key !== pair.key))}
            >
              <X size={16} />
            </button>
          </div>
          {pair.kind === "text" && (
            <TextBox
              label="Value"
              value={pair.value as string}
              available={props.available}
              onChange={(value) => change(pair.key, { value })}
            />
          )}
          {pair.kind === "number" && (
            <input
              type="number"
              step="any"
              aria-label="Value"
              defaultValue={pair.value as number}
              onChange={(event) => change(pair.key, { value: Number(event.target.value) })}
            />
          )}
          {pair.kind === "list" && (
            <ListBox
              value={pair.value as string[]}
              onChange={(value) => change(pair.key, { value })}
            />
          )}
          {pair.kind === "other" && (
            <JsonBox
              value={pair.value}
              available={[]}
              onChange={(value) => change(pair.key, { value })}
            />
          )}
        </div>
      ))}
      <button
        type="button"
        onClick={() =>
          update([...pairs, { key: nextKey.current++, name: "", value: "", kind: "text" }])
        }
      >
        <Plus size={16} aria-hidden /> Add a value
      </button>
    </fieldset>
  );
}
