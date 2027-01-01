import {
  Background,
  type Connection as FlowConnection,
  Controls,
  type Edge,
  MarkerType,
  ReactFlow,
  useEdgesState,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import { CircleStop, Play, Plus, Save, Trash2, Undo2 } from "lucide-react";
import { type DragEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "./api";
import { BlockIcon, BlockNode, type FlowNode } from "./BlockNode";
import {
  availableValues,
  type Block,
  type BlockType,
  type Connection,
  connectionProblem,
  fieldLabel,
  missingFields,
  newBlock,
  renameReferences,
  type Run,
  type RunSummary,
  type SavedWorkflow,
  type Workflow,
  type WorkflowSummary,
} from "./model";
import { HistoryPanel, ResultPanel, SettingsPanel } from "./Panel";

const nodeTypes = { block: BlockNode };
const FIT = { maxZoom: 1, padding: "40px" } as const;
const DRAG_TYPE = "application/agentflow-block";

const toNode = (block: Block): FlowNode => ({
  id: block.id,
  type: "block",
  position: block.position,
  data: { block },
});

const toEdge = ({ source, target, branch }: Connection): Edge => ({
  id: `${source}:${branch ?? ""}:${target}`,
  source,
  target,
  sourceHandle: branch,
  markerEnd: { type: MarkerType.ArrowClosed },
});

const toConnection = (edge: Edge): Connection => ({
  source: edge.source,
  target: edge.target,
  branch: (edge.sourceHandle as Connection["branch"]) ?? null,
});

interface Props {
  kinds: Record<string, BlockType>;
  workflows: WorkflowSummary[];
  initial: SavedWorkflow | null;
  onOpen: (id: string | null) => Promise<void>;
  onListChange: () => Promise<WorkflowSummary[]>;
}

export function Editor({ kinds, workflows, initial, onOpen, onListChange }: Props) {
  const flow = useReactFlow<FlowNode>();
  const [id, setId] = useState(initial?.id ?? null);
  const [name, setName] = useState(initial?.name ?? "New workflow");
  const [enabled, setEnabled] = useState(initial?.enabled ?? false);
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>(
    (initial?.blocks ?? [newBlock(kinds.manual_trigger, [], { x: 0, y: 0 })]).map(toNode),
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(
    (initial?.connections ?? []).map(toEdge),
  );
  const [history, setHistory] = useState<{ nodes: FlowNode[]; edges: Edge[] }[]>([]);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [tab, setTab] = useState<"settings" | "result">("settings");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const confirmDelete = useRef<HTMLDialogElement>(null);

  const blocks = useMemo(
    () => nodes.map((node) => ({ ...node.data.block, position: node.position })),
    [nodes],
  );
  const connections = useMemo(() => edges.map(toConnection), [edges]);
  const workflow: Workflow = { name: name.trim(), enabled, blocks, connections };
  const current = JSON.stringify(workflow);
  const [saved, setSaved] = useState(initial ? current : "");
  const unsaved = current !== saved;
  const trigger = blocks.find((block) => kinds[block.type].is_trigger);
  const selected = blocks.find((block) => nodes.find((n) => n.id === block.id)?.selected);

  const remember = () => setHistory((past) => [...past.slice(-49), { nodes, edges }]);
  const undo = () => {
    const last = history.at(-1);
    if (!last) return;
    setHistory(history.slice(0, -1));
    // Only undo what was added, removed or connected, not text typed or blocks moved since.
    setNodes(
      last.nodes.map(
        (old) =>
          nodes.find(
            (now) => now.id === old.id && now.data.block.type === old.data.block.type,
          ) ?? old,
      ),
    );
    setEdges(last.edges);
  };

  // Shows an action's error, and keeps the buttons from being pressed twice.
  const attempt = async (action: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : `Something went wrong: ${error}`);
    } finally {
      setBusy(false);
    }
  };

  const save = async (change: Partial<Workflow> = {}) => {
    const next = { ...workflow, ...change };
    if (!next.name) throw new ApiError("Give the workflow a name", 0);
    for (const block of next.blocks) {
      const missing = missingFields(block, kinds[block.type]);
      if (missing.length)
        throw new ApiError(`${block.id}: fill in ${missing.map(fieldLabel).join(", ")}`, 0);
      if (block.for_each === "") throw new ApiError(`${block.id}: choose a list to run for`, 0);
    }
    const result = await api.save(id, next);
    setId(result.id);
    setName(next.name);
    setEnabled(next.enabled);
    setSaved(JSON.stringify(next));
    await onListChange();
    return result.id;
  };

  const refreshRuns = useCallback(async () => {
    if (id) setRuns(await api.runs(id));
  }, [id]);

  // Runs can also start on schedule, so the list is checked now and then.
  useEffect(() => {
    refreshRuns().catch(() => {});
    const timer = setInterval(() => refreshRuns().catch(() => {}), 10_000);
    return () => clearInterval(timer);
  }, [refreshRuns]);

  // Follow the shown run until it ends.
  const following = run?.status === "running" ? run.id : null;
  useEffect(() => {
    if (!following) return;
    let stopped = false;
    const timer = setInterval(async () => {
      try {
        const next = await api.run(following);
        if (stopped) return;
        setRun(next);
        if (next.status !== "running") refreshRuns().catch(() => {});
      } catch (error) {
        if (!stopped) setProblem((error as ApiError).message);
      }
    }, 1000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [following, refreshRuns]);

  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [unsaved]);

  const start = () =>
    attempt(async () => {
      const workflowId = unsaved || !id ? await save() : id;
      const started = await api.start(workflowId);
      setRun(await api.run(started.id));
      setRuns(await api.runs(workflowId));
      setTab("result");
    });

  const add = (kind: BlockType, position?: Block["position"]) => {
    const taken = blocks.map((block) => block.id);
    remember();
    if (kind.is_trigger && trigger) {
      // A workflow has one start, so choosing the other kind swaps it.
      if (trigger.type === kind.type) return select(trigger.id);
      const swapped = newBlock(kind, taken, trigger.position);
      swapped.settings.input = trigger.settings.input ?? {};
      swapped.id = trigger.id;
      setNodes((now) =>
        now.map((node) =>
          node.id === trigger.id ? { ...node, selected: true, data: { block: swapped } } : { ...node, selected: false },
        ),
      );
      if (kind.type !== "schedule_trigger") setEnabled(false);
      return setTab("settings");
    }
    // Without a drop point, go to the right of the selected or last block, and connect to it.
    const after = position ? undefined : (selected ?? blocks.at(-1));
    const beside = after ? { x: after.position.x + 280, y: after.position.y } : { x: 0, y: 0 };
    while (!position && blocks.some((b) => Math.abs(b.position.x - beside.x) < 200 && Math.abs(b.position.y - beside.y) < 90))
      beside.y += 110;
    const block = newBlock(kind, taken, position ?? beside);
    setNodes((now) => [
      ...now.map((node) => ({ ...node, selected: false })),
      { ...toNode(block), selected: true },
    ]);
    if (after) {
      const branch = after.type !== "condition" ? null
        : connections.some((c) => c.source === after.id && c.branch === "true") ? "false" : "true";
      setEdges((now) => [...now, toEdge({ source: after.id, target: block.id, branch })]);
    }
    setTab("settings");
    if (!position) requestAnimationFrame(() => flow.fitView({ ...FIT, duration: 200 }));
  };

  const select = (blockId: string) =>
    setNodes((now) => now.map((node) => ({ ...node, selected: node.id === blockId })));

  const change = (block: Block) => {
    setProblem(null);
    setNodes((now) =>
      now.map((node) => (node.id === block.id ? { ...node, data: { block } } : node)),
    );
  };

  const rename = (from: string, to: string): string | null => {
    if (!to) return "A block needs a name";
    if (["item", "secrets"].includes(to) || blocks.some((block) => block.id === to))
      return "This name is already taken";
    setHistory([]); // Older steps would bring back references to the old name.
    setNodes((now) =>
      now.map((node) => {
        const block = renameReferences(node.data.block, from, to);
        return node.id === from
          ? { ...node, id: to, data: { block: { ...block, id: to } } }
          : { ...node, data: { block } };
      }),
    );
    setEdges((now) =>
      now.map((edge) => {
        const { source, target, branch } = toConnection(edge);
        return toEdge({
          source: source === from ? to : source,
          target: target === from ? to : target,
          branch,
        });
      }),
    );
    setRun(null); // Its steps carry the old name.
    return null;
  };

  const problemWith = (link: FlowConnection | Edge) =>
    connectionProblem(
      blocks.find((block) => block.id === link.source)!,
      blocks.find((block) => block.id === link.target)!,
      connections,
      (type) => kinds[type].is_trigger,
    );

  const connect = (link: FlowConnection) => {
    const edge = toEdge(toConnection(link as Edge));
    if (edges.some((other) => other.id === edge.id)) return;
    remember();
    setEdges((now) => [...now, edge]);
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    const kind = kinds[event.dataTransfer.getData(DRAG_TYPE)];
    if (kind) add(kind, flow.screenToFlowPosition({ x: event.clientX, y: event.clientY }));
  };

  const switchTo = (next: string | null) => {
    if (unsaved && !confirm("Leave without saving your changes?")) return;
    attempt(() => onOpen(next));
  };

  const steps = new Map(run?.steps.map((step) => [step.block, step]));
  const shownNodes = nodes.map((node) => ({
    ...node,
    data: {
      ...node.data,
      kind: kinds[node.data.block.type],
      status: steps.get(node.id)?.status,
      missing: missingFields(node.data.block, kinds[node.data.block.type]),
    },
  }));

  const palette = (title: string, items: BlockType[]) => (
    <section>
      <h2>{title}</h2>
      {items.map((kind) => (
        <button
          key={kind.type}
          type="button"
          className="palette-item"
          draggable
          onDragStart={(event) => event.dataTransfer.setData(DRAG_TYPE, kind.type)}
          onClick={() => add(kind)}
        >
          <BlockIcon kind={kind} />
          {kind.label}
        </button>
      ))}
    </section>
  );
  const allKinds = Object.values(kinds);

  return (
    <div className="editor">
      <header className="bar">
        <select
          aria-label="Open a workflow"
          value={id ?? ""}
          onChange={(event) => switchTo(event.target.value)}
        >
          {!id && <option value="">Not saved yet</option>}
          {workflows.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <button type="button" onClick={() => switchTo(null)}>
          <Plus size={16} aria-hidden /> New
        </button>
        <input
          className="name"
          type="text"
          aria-label="Workflow name"
          maxLength={200}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <span className="saved-state" role="status">
          {unsaved ? "Not saved" : "Saved"}
        </span>
        {id && (
          <button
            type="button"
            className="icon"
            aria-label="Delete workflow"
            title="Delete workflow"
            onClick={() => confirmDelete.current?.showModal()}
          >
            <Trash2 size={18} />
          </button>
        )}
        <span className="spacer" />
        {trigger?.type === "schedule_trigger" && (
          <label className="check" title="Saves the workflow too">
            <input
              type="checkbox"
              role="switch"
              checked={enabled}
              disabled={busy}
              onChange={(event) => {
                const on = event.target.checked;
                setEnabled(on);
                attempt(async () => {
                  try {
                    await save({ enabled: on });
                  } catch (error) {
                    setEnabled(!on);
                    throw error;
                  }
                });
              }}
            />
            Schedule on
          </label>
        )}
        <button type="button" onClick={undo} disabled={!history.length}>
          <Undo2 size={16} aria-hidden /> Undo
        </button>
        <button
          type="button"
          disabled={busy || !unsaved}
          onClick={() => attempt(async () => void (await save()))}
        >
          <Save size={16} aria-hidden /> Save
        </button>
        {run?.status === "running" ? (
          <button type="button" className="danger" onClick={() => attempt(() => api.cancel(run.id))}>
            <CircleStop size={16} aria-hidden /> Stop
          </button>
        ) : (
          <button type="button" className="primary" disabled={busy} onClick={start}>
            <Play size={16} aria-hidden /> Run
          </button>
        )}
      </header>

      {problem && (
        <div className="error-bar" role="alert">
          <span>{problem}</span>
          <button type="button" onClick={() => setProblem(null)}>
            Close
          </button>
        </div>
      )}

      <nav className="palette" aria-label="Blocks">
        {palette("Start", allKinds.filter((kind) => kind.is_trigger))}
        {palette("Blocks", allKinds.filter((kind) => !kind.is_trigger))}
        <p className="hint">Click a block to add it, or drag it onto the canvas.</p>
      </nav>

      <main className="canvas" onDragOver={(event) => event.preventDefault()} onDrop={drop}>
        <ReactFlow
          nodes={shownNodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={connect}
          isValidConnection={(link) => problemWith(link) === null}
          onBeforeDelete={async () => {
            remember();
            return true;
          }}
          deleteKeyCode={["Delete", "Backspace"]}
          fitView
          fitViewOptions={FIT}
        >
          <Background />
          <Controls showInteractive={false} />
        </ReactFlow>
      </main>

      <aside className="panel" aria-label="Details">
        {selected ? (
          <>
            <div className="tabs">
              <button
                type="button"
                aria-pressed={tab === "settings"}
                onClick={() => setTab("settings")}
              >
                Settings
              </button>
              <button
                type="button"
                aria-pressed={tab === "result"}
                onClick={() => setTab("result")}
              >
                Result
              </button>
            </div>
            {tab === "settings" ? (
              <SettingsPanel
                // Swapping the start block keeps its name but changes its form.
                key={`${selected.id}:${selected.type}:${history.length}`}
                block={selected}
                kind={kinds[selected.type]}
                available={availableValues(
                  selected,
                  blocks,
                  connections,
                  kinds,
                  selected.for_each !== null,
                )}
                onChange={change}
                onRename={(to) => rename(selected.id, to)}
                onRemove={() => flow.deleteElements({ nodes: [{ id: selected.id }] })}
              />
            ) : (
              <ResultPanel step={steps.get(selected.id)} />
            )}
          </>
        ) : (
          <HistoryPanel
            runs={runs}
            shown={run}
            onShow={(runId) => attempt(async () => setRun(await api.run(runId)))}
          />
        )}
      </aside>

      <dialog ref={confirmDelete}>
        <h2>Delete {name}?</h2>
        <p>This also deletes its run history. You cannot undo it.</p>
        <form method="dialog">
          <button type="submit">Keep it</button>
          <button
            type="submit"
            className="danger"
            onClick={() =>
              attempt(async () => {
                await api.remove(id!);
                const left = await onListChange();
                await onOpen(left[0]?.id ?? null);
              })
            }
          >
            Delete
          </button>
        </form>
      </dialog>
    </div>
  );
}
