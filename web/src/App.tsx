import { ReactFlowProvider } from "@xyflow/react";
import { useCallback, useEffect, useState } from "react";
import { ApiError, api, setToken } from "./api";
import { Editor } from "./Editor";
import type { BlockType, SavedWorkflow, WorkflowSummary } from "./model";

export function App() {
  const [kinds, setKinds] = useState<Record<string, BlockType> | null>(null);
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([]);
  // `key` makes a fresh editor for each workflow that is opened.
  const [open, setOpen] = useState<{ key: number; workflow: SavedWorkflow | null }>({
    key: 0,
    workflow: null,
  });
  const [problem, setProblem] = useState<ApiError | null>(null);

  const show = useCallback(
    (workflow: SavedWorkflow | null) => setOpen((now) => ({ key: now.key + 1, workflow })),
    [],
  );

  const load = useCallback(async () => {
    try {
      const [types, found] = await Promise.all([api.blockTypes(), api.workflows()]);
      if (found[0]) show(await api.workflow(found[0].id));
      setWorkflows(found);
      setKinds(Object.fromEntries(types.map((kind) => [kind.type, kind])));
      setProblem(null);
    } catch (error) {
      setProblem(error as ApiError);
    }
  }, [show]);

  useEffect(() => {
    load();
  }, [load]);

  if (problem?.status === 401) return <TokenForm onDone={load} />;
  if (problem)
    return (
      <main className="notice">
        <h1>Could not load your workflows</h1>
        <p>{problem.message}</p>
        <button type="button" className="primary" onClick={load}>
          Try again
        </button>
      </main>
    );
  if (!kinds) return <main className="notice">Loading...</main>;
  return (
    <ReactFlowProvider key={open.key}>
      <Editor
        kinds={kinds}
        workflows={workflows}
        initial={open.workflow}
        onOpen={async (id) => show(id ? await api.workflow(id) : null)}
        onListChange={async () => {
          const found = await api.workflows();
          setWorkflows(found);
          return found;
        }}
      />
    </ReactFlowProvider>
  );
}

function TokenForm({ onDone }: { onDone: () => void }) {
  const [text, setText] = useState("");
  return (
    <main className="notice">
      <h1>Connect to the engine</h1>
      <p>
        Open the link that <code>agentflow serve</code> printed, or paste the part after{" "}
        <code>token=</code> here.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          setToken(text);
          onDone();
        }}
      >
        <input
          aria-label="Token"
          type="password"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <button type="submit" className="primary" disabled={!text.trim()}>
          Connect
        </button>
      </form>
    </main>
  );
}
