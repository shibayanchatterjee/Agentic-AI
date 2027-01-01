import { Handle, type Node, type NodeProps, Position } from "@xyflow/react";
import {
  Bot,
  Clock,
  GitBranch,
  Globe,
  type LucideIcon,
  MessageSquareText,
  Play,
  Square,
  TrendingUp,
} from "lucide-react";
import { type Block, type BlockType, fieldLabel, type Status } from "./model";

const ICONS: Record<string, LucideIcon> = {
  manual_trigger: Play,
  schedule_trigger: Clock,
  web_request: Globe,
  condition: GitBranch,
  llm: MessageSquareText,
  agent: Bot,
  stock_research: TrendingUp,
};

const AI = new Set(["llm", "agent", "stock_research"]);

export function BlockIcon({ kind }: { kind: BlockType }) {
  const Icon = ICONS[kind.type] ?? Square;
  const group = kind.is_trigger ? "start" : AI.has(kind.type) ? "ai" : "plain";
  return (
    <span className={`block-icon ${group}`} aria-hidden>
      <Icon size={18} />
    </span>
  );
}

const STATUS_TEXT: Record<Status, string> = {
  running: "Running",
  succeeded: "Done",
  failed: "Failed",
  skipped: "Skipped",
  cancelled: "Stopped",
  interrupted: "Interrupted",
};

export const StatusPill = ({ status }: { status: Status }) => (
  <span className={`pill ${status}`}>{STATUS_TEXT[status]}</span>
);

export type BlockNodeData = {
  block: Block;
  kind?: BlockType;
  status?: Status;
  missing?: string[];
};
export type FlowNode = Node<BlockNodeData, "block">;

export function BlockNode({ data, selected }: NodeProps<FlowNode>) {
  const { block, kind, status, missing } = data;
  if (!kind) return null;
  const branches = block.type === "condition";
  return (
    <div className={`block${selected ? " selected" : ""}${status ? ` is-${status}` : ""}`}>
      {!kind.is_trigger && <Handle type="target" position={Position.Left} />}
      <BlockIcon kind={kind} />
      <div className="block-text">
        <strong>{block.id}</strong>
        <span>
          {kind.label}
          {block.for_each !== null && ", once per item"}
        </span>
        {status && <StatusPill status={status} />}
        {!status && !!missing?.length && (
          <span className="pill missing">Needs {missing.map(fieldLabel).join(", ")}</span>
        )}
      </div>
      {branches ? (
        <>
          <span className="branch true">true</span>
          <Handle id="true" type="source" position={Position.Right} className="true" />
          <span className="branch false">false</span>
          <Handle id="false" type="source" position={Position.Right} className="false" />
        </>
      ) : (
        <Handle type="source" position={Position.Right} />
      )}
    </div>
  );
}
