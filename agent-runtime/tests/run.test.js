import assert from "node:assert/strict";
import test from "node:test";

import { createModels, fauxAssistantMessage, fauxProvider, fauxText, fauxToolCall } from "@earendil-works/pi-ai";

import { buildSystemPrompt, readPromptFile, runSession } from "../src/run.js";
import * as submitObservations from "../src/tools/submit-observations.js";

const SCHEMA = {
  title: "PadFooting",
  type: "object",
  properties: { mark: { type: "string" }, depth_m: { type: "number" } },
  required: ["mark", "depth_m"],
};

const REQUEST = {
  project_id: "p1",
  frame_version: 1,
  element: "example_pad_footing",
  page_id: "pg1",
  bbox: [0, 0, 200, 100],
  schema: SCHEMA,
  prompt_file: "example_pad_footing.md",
};

const GOOD = [{ storey: "Ground", values: { mark: "F1", depth_m: 0.6 } }];

function fakeBackend({ accept = true } = {}) {
  const backend = {
    saved: [],
    crops: [],
    async getFrame() {
      return { version: 1, pages: [{ page_id: "pg1", width_px: 1000, height_px: 800, metres_per_pixel: 0.01 }], storeys: [] };
    },
    async crop(pageId, bbox) {
      backend.crops.push([pageId, bbox]);
      return Buffer.from("png").toString("base64");
    },
    async submitObservations(projectId, element, frameVersion, observations) {
      if (!accept) return { ok: false, errors: [{ index: 0, detail: "depth_m is required" }] };
      backend.saved.push(...observations);
      return { ok: true, ids: observations.map((_, index) => `obs${index}`) };
    },
  };
  return backend;
}

function setup(responses) {
  const faux = fauxProvider();
  const models = createModels();
  models.setProvider(faux.provider);
  faux.setResponses(responses);
  return { models, model: faux.getModel() };
}

const call = (name, args) => fauxAssistantMessage([fauxToolCall(name, args)], { stopReason: "toolUse" });
const readPrompt = async (file) => (file === "element-reader.md" ? "BASE PROMPT" : "ELEMENT PROMPT");

function run(responses, backend, options = {}) {
  const events = [];
  const result = runSession({
    ...setup(responses),
    backend,
    request: REQUEST,
    emit: (event) => events.push(event),
    maxTurns: 6,
    readPrompt,
    ...options,
  });
  return { result, events };
}

test("accepted on the first valid submit", async () => {
  const backend = fakeBackend();
  const { result, events } = run(
    [call("read_project", {}), call("submit_observations", { observations: GOOD })],
    backend,
  );
  assert.deepEqual(await result, { status: "accepted", ids: ["obs0"] });
  assert.deepEqual(backend.saved, GOOD);
  assert.deepEqual(backend.crops[0], ["pg1", [0, 0, 200, 100]]);
  assert.deepEqual(
    events.filter((e) => e.type === "tool").map((e) => e.name),
    ["read_project", "submit_observations"],
  );
});

test("a rejected submit can be fixed once", async () => {
  let attempts = 0;
  const backend = fakeBackend();
  const submit = backend.submitObservations;
  backend.submitObservations = async (...args) => {
    attempts += 1;
    return attempts === 1 ? { ok: false, errors: [{ index: 0, detail: "bad" }] } : submit(...args);
  };
  const { result } = run(
    [call("submit_observations", { observations: GOOD }), call("submit_observations", { observations: GOOD })],
    backend,
  );
  assert.equal((await result).status, "accepted");
});

test("fails after two rejected submits and nothing is saved", async () => {
  const backend = fakeBackend({ accept: false });
  const { result } = run(
    [call("submit_observations", { observations: GOOD }), call("submit_observations", { observations: GOOD })],
    backend,
  );
  assert.deepEqual(await result, { status: "failed", reason: "observations were rejected twice" });
  assert.deepEqual(backend.saved, []);
});

test("fails when the agent stops without submitting", async () => {
  const { result, events } = run(
    [fauxAssistantMessage([fauxText("I see a footing.")]), fauxAssistantMessage([fauxText("Still no tool call.")])],
    fakeBackend(),
  );
  assert.deepEqual(await result, { status: "failed", reason: "agent stopped without submitting" });
  assert.deepEqual(events.find((e) => e.type === "text"), { type: "text", text: "I see a footing." });
});

test("fails at the turn limit", async () => {
  const { result } = run([call("read_project", {}), call("read_project", {})], fakeBackend(), { maxTurns: 2 });
  assert.deepEqual(await result, { status: "failed", reason: "turn limit reached" });
});

test("a backend failure ends the run with its message", async () => {
  const backend = fakeBackend();
  backend.crop = async () => {
    throw new Error("backend is down");
  };
  const { result } = run([call("read_project", {})], backend);
  assert.deepEqual(await result, { status: "failed", reason: "backend is down" });
});

test("unknown tools get an error result instead of crashing", async () => {
  const backend = fakeBackend();
  const { result } = run(
    [call("delete_everything", {}), call("submit_observations", { observations: GOOD })],
    backend,
  );
  assert.equal((await result).status, "accepted");
});

test("system prompt joins base prompt, element prompt and schema", async () => {
  const prompt = await buildSystemPrompt(REQUEST, readPrompt);
  assert.match(prompt, /^BASE PROMPT/);
  assert.match(prompt, /ELEMENT PROMPT/);
  assert.match(prompt, /"required":\["mark","depth_m"\]/);
});

test("element prompt file names cannot leave the prompts folder", async () => {
  const { readPromptFile } = await import("../src/run.js");
  await assert.rejects(readPromptFile("../package.json"), /Invalid prompt file/);
  assert.match(await readPromptFile("element-reader.md"), /submit_observations/);
});

test("submit tool hoists $defs so references resolve from the tool root", async () => {
  const { definitionFor } = await import("../src/tools/submit-observations.js");
  const schema = {
    type: "object",
    properties: { kind: { $ref: "#/$defs/Kind" } },
    $defs: { Kind: { enum: ["a", "b"], type: "string" } },
  };
  const parameters = definitionFor(schema).parameters;
  assert.deepEqual(parameters.$defs, schema.$defs);
  const values = parameters.properties.observations.items.properties.values;
  assert.equal(values.$defs, undefined);
  assert.deepEqual(values.properties.kind, { $ref: "#/$defs/Kind" });
});

test("a second submit in the same reply is not saved again", async () => {
  const backend = fakeBackend();
  const twice = fauxAssistantMessage(
    [fauxToolCall("submit_observations", { observations: GOOD }), fauxToolCall("submit_observations", { observations: GOOD })],
    { stopReason: "toolUse" },
  );
  const { result } = run([twice], backend);
  assert.equal((await result).status, "accepted");
  assert.equal(backend.saved.length, 1);
});

test("an unsupported model error tells you how to pick one", async () => {
  const refused = fauxAssistantMessage([], {
    stopReason: "error",
    errorMessage: "Codex error: The 'x' model is not supported when using Codex with a ChatGPT account.",
  });
  const { result } = run([refused], fakeBackend());
  const { status, reason } = await result;
  assert.equal(status, "failed");
  assert.match(reason, /not supported/);
  assert.match(reason, /npm run models/);
});

test("submitting empty observations is rejected with actionable error to inspect full page and General Notes", async () => {
  const backend = fakeBackend();
  const state = { accepted: null, failedSubmits: 0 };
  const toolResult = await submitObservations.run({ observations: [] }, { backend, request: REQUEST, state });
  assert.equal(toolResult.isError, true);
  assert.match(toolResult.content[0].text, /No observations were submitted/);
  assert.match(toolResult.content[0].text, /read_vectors on the page without bounding box coordinates/);
  assert.match(toolResult.content[0].text, /General Notes/);
  assert.equal(state.failedSubmits, 1);
  assert.equal(state.accepted, null);
  assert.equal(backend.saved.length, 0);
});

test("an empty submit followed by a valid submit succeeds in runSession", async () => {
  const backend = fakeBackend();
  const { result } = run(
    [call("submit_observations", { observations: [] }), call("submit_observations", { observations: GOOD })],
    backend,
  );
  assert.equal((await result).status, "accepted");
  assert.deepEqual(backend.saved, GOOD);
});

test("two empty submits fail the session rather than falsely accepting", async () => {
  const backend = fakeBackend();
  const { result } = run(
    [call("submit_observations", { observations: [] }), call("submit_observations", { observations: [] })],
    backend,
  );
  assert.deepEqual(await result, { status: "failed", reason: "observations were rejected twice" });
  assert.equal(backend.saved.length, 0);
});

test("slab formwork prompt instructs reading whole-page text and General Notes when missing from plan box", async () => {
  const prompt = await readPromptFile("slab_formwork.md");
  assert.match(prompt, /read_vectors\(\{ page_id \}\)/);
  assert.match(prompt, /GENERAL NOTES/);
  assert.match(prompt, /Slab thickness: 150 mm/);
  assert.match(prompt, /Never submit an empty observations list without a reason/);
  assert.match(prompt, /Do NOT override more specific bay annotations/);
  assert.match(prompt, /no_elements_found/);
  assert.match(prompt, /Grid dimensions vs slab boundaries/);
  assert.match(prompt, /Multiple slab thickness zones across floor/);
  assert.match(prompt, /Central core, stair, and service bays/);
  assert.match(prompt, /Propping height vs datum elevations/);
});

test("submitting empty observations with no_elements_found and reason succeeds cleanly without error", async () => {
  const backend = fakeBackend();
  const state = { accepted: null, failedSubmits: 0 };
  const reason = "Page 1 is titled 'Columns & Walls up to 1st Floor' and contains no slab formwork";
  const toolResult = await submitObservations.run(
    { observations: [], no_elements_found: true, reason },
    { backend, request: REQUEST, state },
  );
  assert.equal(toolResult.isError, false);
  assert.match(toolResult.content[0].text, /Reported no suitable .*pad_footing elements on target page/);
  assert.equal(state.failedSubmits, 0);
  assert.deepEqual(state.accepted, []);
  assert.equal(state.reason, reason);
  assert.equal(backend.saved.length, 0);
});

test("an empty no-elements result is rejected when the backend rejects it", async () => {
  const backend = fakeBackend({ accept: false });
  const state = { accepted: null, failedSubmits: 0 };
  const toolResult = await submitObservations.run(
    { observations: [], no_elements_found: true, reason: "No slabs", replace_storeys: ["Ground"] },
    { backend, request: REQUEST, state },
  );
  assert.equal(toolResult.isError, true);
  assert.equal(state.accepted, null);
  assert.equal(state.failedSubmits, 1);
});

test("runSession accepts empty observations when no_elements_found is true", async () => {
  const backend = fakeBackend();
  const reason = "Drawing is a foundation plan with no slabs";
  const { result } = run(
    [call("submit_observations", { observations: [], no_elements_found: true, reason })],
    backend,
  );
  const res = await result;
  assert.equal(res.status, "accepted");
  assert.deepEqual(res.ids, []);
  assert.equal(res.reason, reason);
  assert.equal(backend.saved.length, 0);
});
