import { Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { BlockIcon, StatusPill } from "./BlockNode";
import { SettingField, TextBox } from "./fields";
import type { Block, BlockType, Run, RunSummary, Step } from "./model";

const when = (time: string) =>
  new Date(time).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

function duration(from: string, to: string | null): string {
  if (!to) return "";
  const seconds = Math.round((Date.parse(to) - Date.parse(from)) / 1000);
  if (seconds < 1) return "under 1 sec";
  return seconds < 60 ? `${seconds} sec` : `${Math.floor(seconds / 60)} min ${seconds % 60} sec`;
}

export function SettingsPanel(props: {
  block: Block;
  kind: BlockType;
  available: string[];
  onChange: (block: Block) => void;
  onRename: (to: string) => string | null;
  onRemove: () => void;
}) {
  const { block, kind, available, onChange } = props;
  const canRepeat = !kind.is_trigger && block.type !== "condition";
  return (
    <>
      <header className="panel-head">
        <BlockIcon kind={kind} />
        <h2>{kind.label}</h2>
        <button type="button" className="icon" aria-label="Delete block" onClick={props.onRemove}>
          <Trash2 size={18} />
        </button>
      </header>
      <NameField key={block.id} name={block.id} onRename={props.onRename} />
      {canRepeat && (
        <div className="field">
          <label className="check">
            <input
              type="checkbox"
              checked={block.for_each !== null}
              onChange={(event) =>
                onChange({ ...block, for_each: event.target.checked ? "" : null })
              }
            />
            Run once for each item in a list
          </label>
          {block.for_each !== null && (
            <>
              <TextBox
                label="List"
                value={block.for_each}
                available={available.filter((value) => value !== "{{ item }}")}
                onChange={(for_each) => onChange({ ...block, for_each })}
              />
              <p className="hint">
                Choose the list here. Then use <code>{"{{ item }}"}</code> in the settings below.
              </p>
            </>
          )}
        </div>
      )}
      {Object.entries(kind.settings.properties).map(([name, field]) => (
        <SettingField
          key={name}
          name={name}
          field={field}
          value={block.settings[name] ?? field.default ?? ""}
          available={available}
          onChange={(value) =>
            onChange({ ...block, settings: { ...block.settings, [name]: value } })
          }
        />
      ))}
    </>
  );
}

function NameField(props: { name: string; onRename: (to: string) => string | null }) {
  const [text, setText] = useState(props.name);
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <div className="field">
      <label htmlFor="block-name">Name</label>
      <input
        id="block-name"
        type="text"
        maxLength={64}
        value={text}
        onChange={(event) => setText(event.target.value.replace(/[^A-Za-z0-9_]/g, "_"))}
        onBlur={() => {
          if (text !== props.name) setProblem(props.onRename(text));
        }}
        onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
      />
      {problem && <p className="error-text">{problem}</p>}
    </div>
  );
}

export function ResultPanel({ step }: { step: Step | undefined }) {
  if (!step)
    return <p className="empty">This block has no result yet. Run the workflow to see one.</p>;
  const outputs = Array.isArray(step.output) ? step.output : [step.output];
  return (
    <>
      <p className="result-head">
        <StatusPill status={step.status} />
        <span>{duration(step.started_at, step.finished_at)}</span>
      </p>
      {step.error && <p className="error-box">{step.error}</p>}
      {step.status === "succeeded" &&
        outputs.map((output, index) => (
          <Output key={index} value={output} />
        ))}
    </>
  );
}

interface Source {
  label: string;
  url: string;
}

function Output({ value }: { value: unknown }) {
  if (!value || typeof value !== "object" || !("text" in value))
    return <pre className="output">{JSON.stringify(value, null, 2)}</pre>;
  const { text, company, sources = [], pages = [], notes = [] } = value as {
    text: string;
    company?: string;
    sources?: Source[];
    pages?: string[];
    notes?: string[];
  };
  const links = [...sources, ...pages.map((url) => ({ label: url, url }))]
    // Addresses can come from a model or a web page, so anything else is left out.
    .filter(({ url }) => /^https?:\/\//.test(url));
  return (
    <section className="output">
      {company && <h3>{company}</h3>}
      <p className="answer">{text}</p>
      {notes.map((note) => (
        <p className="note" key={note}>
          {note}
        </p>
      ))}
      {links.length > 0 && (
        <ul>
          {links.map(({ label, url }) => (
            <li key={url}>
              <a href={url} target="_blank" rel="noreferrer">
                {label}
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function HistoryPanel(props: {
  runs: RunSummary[];
  shown: Run | null;
  onShow: (id: string) => void;
}) {
  // Redraw now and then, so that a running entry does not look stuck.
  const [, tick] = useState(0);
  const running = props.runs.some((run) => run.status === "running");
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [running]);
  return (
    <>
      <header className="panel-head">
        <h2>Runs</h2>
      </header>
      <p className="hint">
        Choose a run to see it on the canvas, then choose a block to see its result.
      </p>
      {props.runs.length === 0 && <p className="empty">This workflow has not run yet.</p>}
      <ul className="runs">
        {props.runs.map((run) => (
          <li key={run.id}>
            <button
              type="button"
              aria-pressed={props.shown?.id === run.id}
              onClick={() => props.onShow(run.id)}
            >
              <StatusPill status={run.status} />
              <span>
                {when(run.started_at)}
                <small>
                  {run.started_by === "schedule" ? "On schedule" : "By hand"}
                  {", "}
                  {duration(run.started_at, run.finished_at ?? new Date().toISOString())}
                </small>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
