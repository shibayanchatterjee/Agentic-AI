import type { BlockType, Run, RunSummary, SavedWorkflow, Workflow, WorkflowSummary } from "./model";

const TOKEN = "agentflow-token";

/** Take the token from the address the engine printed, and remove it from the address bar. */
export function readTokenFromAddress() {
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (token) {
    localStorage.setItem(TOKEN, token);
    history.replaceState(null, "", location.pathname);
  }
}

export const setToken = (token: string) => localStorage.setItem(TOKEN, token.trim());

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${localStorage.getItem(TOKEN) ?? ""}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The engine is not answering. Check that its window is still open.", 0);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? detail.map((d) => String(d.msg).replace(/^Value error, /, "")).join("\n")
      : (detail ?? `The engine answered with error ${response.status}`);
    throw new ApiError(message, response.status);
  }
  return data;
}

export const api = {
  blockTypes: () => call<BlockType[]>("GET", "/blocks"),
  workflows: () => call<WorkflowSummary[]>("GET", "/workflows"),
  workflow: (id: string) => call<SavedWorkflow>("GET", `/workflows/${id}`),
  save: (id: string | null, workflow: Workflow) =>
    id
      ? call<SavedWorkflow>("PUT", `/workflows/${id}`, workflow)
      : call<SavedWorkflow>("POST", "/workflows", workflow),
  remove: (id: string) => call<void>("DELETE", `/workflows/${id}`),
  start: (id: string) => call<{ id: string }>("POST", `/workflows/${id}/runs`, {}),
  runs: (id: string) => call<RunSummary[]>("GET", `/workflows/${id}/runs`),
  run: (id: string) => call<Run>("GET", `/runs/${id}`),
  cancel: (id: string) => call<void>("POST", `/runs/${id}/cancel`),
};
