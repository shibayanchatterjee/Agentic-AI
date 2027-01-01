import { expect, test } from "vitest";
import {
  availableValues,
  type Block,
  type BlockType,
  connectionProblem,
  missingFields,
  newBlock,
  renameReferences,
} from "./model";

const kinds: Record<string, BlockType> = {
  start: {
    type: "start",
    label: "",
    is_trigger: true,
    outputs: ["started_at"],
    settings: { properties: { at: { format: "time" }, input: { default: {} } }, required: ["at"] },
  },
  llm: {
    type: "llm",
    label: "",
    is_trigger: false,
    outputs: ["text"],
    settings: { properties: { prompt: { type: "string", minLength: 1 } }, required: ["prompt"] },
  },
};
const block = (id: string, type = "llm", extra: Partial<Block> = {}): Block => ({
  id,
  type,
  settings: {},
  for_each: null,
  position: { x: 0, y: 0 },
  ...extra,
});
const link = (source: string, target: string) => ({ source, target, branch: null });

test("new blocks get defaults, a free name and their own copy of the defaults", () => {
  const made = newBlock(kinds.start, ["start", "start_1"], { x: 1, y: 2 });
  expect(made).toMatchObject({ id: "start_2", settings: { at: "07:00", input: {} } });
  expect(made.settings.input).not.toBe(kinds.start.settings.properties.input.default);
});

test("empty required settings are reported", () => {
  expect(missingFields(newBlock(kinds.llm, [], { x: 0, y: 0 }), kinds.llm)).toEqual(["prompt"]);
  expect(missingFields(block("a", "llm", { settings: { prompt: "x" } }), kinds.llm)).toEqual([]);
});

test("loops and connections into a start block are refused", () => {
  const problem = (from: Block, to: Block) =>
    connectionProblem(from, to, [link("a", "b"), link("b", "c")], (type) => type === "start");
  expect(problem(block("c"), block("a"))).toMatch("loop");
  expect(problem(block("a"), block("a"))).toMatch("loop");
  expect(problem(block("a"), block("s", "start"))).toMatch("start block");
  expect(problem(block("a"), block("c"))).toBeNull();
});

test("renaming changes references to that block only", () => {
  const before = block("x", "llm", {
    settings: { prompt: "{{ a.text }} {{a}} {{ ab.text }} {{ b.a }} a", list: ["{{ a.1 }}"] },
    for_each: "{{ a.names }}",
  });
  const after = renameReferences(before, "a", "z");
  expect(after.settings).toEqual({
    prompt: "{{ z.text }} {{z}} {{ ab.text }} {{ b.a }} a",
    list: ["{{ z.1 }}"],
  });
  expect(after.for_each).toBe("{{ z.names }}");
});

test("only values from earlier blocks are offered", () => {
  const start = block("s", "start", { settings: { input: { tickers: [], "bad name": 1 } } });
  const blocks = [start, block("each", "llm", { for_each: "x" }), block("b"), block("later")];
  const links = [link("s", "each"), link("each", "b"), link("b", "later")];
  expect(availableValues(blocks[2], blocks, links, kinds, true)).toEqual([
    "{{ item }}",
    "{{ s.tickers }}",
    "{{ s.started_at }}",
    "{{ each }}",
  ]);
});
