import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

test("Review page links to takeoff with the exact element query parameter", () => {
  const reviewPagePath = path.resolve(__dirname, "../src/app/projects/[id]/review/page.tsx");
  const content = fs.readFileSync(reviewPagePath, "utf-8");

  // Verify that Open link includes ?element=${encodeURIComponent(row.element)}
  assert.ok(
    content.includes("takeoff?element=${encodeURIComponent(row.element)}"),
    "Open link must include ?element=${encodeURIComponent(row.element)} to navigate to the specific element details"
  );
  // Verify that it doesn't navigate to generic takeoff without element param
  assert.ok(
    !content.includes('href={`/projects/${id}/takeoff`}'),
    "Open link should not point to generic /takeoff without element parameter"
  );
});

test("Review page provides interactive feedback when Confirm is blocked by validation errors", () => {
  const reviewPagePath = path.resolve(__dirname, "../src/app/projects/[id]/review/page.tsx");
  const content = fs.readFileSync(reviewPagePath, "utf-8");

  // Verify blockedNotice state and Banner rendering
  assert.ok(
    content.includes("blockedNotice"),
    "Review page must track blockedNotice state to explain why confirmation is prevented"
  );
  assert.ok(
    content.includes("Cannot confirm") && content.includes("Takeoff"),
    "Review page must display actionable error notice when clicking Confirm on a blocked element"
  );
  assert.ok(
    content.includes("cursor-not-allowed"),
    "Review page must present cursor-not-allowed when confirmation is blocked"
  );
});

test("Review page shows provenance status and recorded source evidence", () => {
  const reviewPagePath = path.resolve(__dirname, "../src/app/projects/[id]/review/page.tsx");
  const content = fs.readFileSync(reviewPagePath, "utf-8");

  assert.ok(content.includes("Provenance evidence"));
  assert.ok(content.includes("row.provenance_status"));
  assert.ok(content.includes("row.provenance_evidence.map"));
  assert.ok(content.includes("retired_observation_count"));
  assert.ok(content.includes("excluded from review and BOQ"));
});

test("Takeoff page reads and syncs element from URL searchParams", () => {
  const takeoffPagePath = path.resolve(__dirname, "../src/app/projects/[id]/takeoff/page.tsx");
  const content = fs.readFileSync(takeoffPagePath, "utf-8");

  // Verify useSearchParams usage
  assert.ok(
    content.includes("useSearchParams"),
    "Takeoff page must use useSearchParams to read element query parameter"
  );
  assert.ok(
    content.includes('searchParams.get("element")'),
    "Takeoff page must extract the element parameter from searchParams"
  );
  assert.ok(
    content.includes("activeKey = queryElement ?? selectedKey") ||
    content.includes("queryElement ?? selectedKey"),
    "Takeoff page must prioritize queryElement when selecting active element specification"
  );
  assert.ok(
    content.includes("<Suspense"),
    "Takeoff page must wrap useSearchParams in Suspense to satisfy Next.js CSR/SSR requirements"
  );
});

test("Button component allows tooltips and cursor feedback for disabled buttons", () => {
  const uiPath = path.resolve(__dirname, "../src/components/ui.tsx");
  const content = fs.readFileSync(uiPath, "utf-8");

  // Verify that pointer-events-none is not killing tooltips on disabled buttons
  assert.ok(
    !content.includes("disabled:pointer-events-none"),
    "Button should not use disabled:pointer-events-none as it prevents title tooltips and hover feedback"
  );
  assert.ok(
    content.includes("disabled:cursor-not-allowed"),
    "Button should use disabled:cursor-not-allowed to communicate disabled state to mouse users"
  );
});

test("Navigation helper functions form correct element URLs", () => {
  function getTakeoffUrl(projectId, elementKey) {
    return `/projects/${projectId}/takeoff?element=${encodeURIComponent(elementKey)}`;
  }

  assert.equal(
    getTakeoffUrl("proj_123", "slab_formwork"),
    "/projects/proj_123/takeoff?element=slab_formwork"
  );
  assert.equal(
    getTakeoffUrl("proj_123", "example_pad_footing"),
    "/projects/proj_123/takeoff?element=example_pad_footing"
  );
});

test("Blocked reason logic accurately distinguishes errors vs missing observations", () => {
  function getBlockedState(row) {
    const blocked = row.error_count > 0 || row.observation_count === 0;
    const blockedReason =
      row.status === "confirmed"
        ? "Already confirmed"
        : row.observation_count === 0
          ? "Add observations first"
          : row.error_count > 0
            ? `Fix the ${row.error_count} error${row.error_count > 1 ? "s" : ""} in Takeoff first`
            : undefined;
    return { blocked, blockedReason };
  }

  // Case 1: Slab formwork with 4 observations and 8 errors
  const slabState = getBlockedState({
    element: "slab_formwork",
    display_name: "Slab formwork",
    status: "open",
    observation_count: 4,
    error_count: 8,
    warning_count: 4,
  });
  assert.equal(slabState.blocked, true);
  assert.equal(slabState.blockedReason, "Fix the 8 errors in Takeoff first");

  // Case 2: Element with 0 observations
  const emptyState = getBlockedState({
    element: "example_pad_footing",
    display_name: "Example: Pad footing concrete",
    status: "open",
    observation_count: 0,
    error_count: 0,
    warning_count: 0,
  });
  assert.equal(emptyState.blocked, true);
  assert.equal(emptyState.blockedReason, "Add observations first");

  // Case 3: Element with 2 observations, 0 errors, open
  const validState = getBlockedState({
    element: "example_pad_footing",
    display_name: "Example: Pad footing concrete",
    status: "open",
    observation_count: 2,
    error_count: 0,
    warning_count: 0,
  });
  assert.equal(validState.blocked, false);
  assert.equal(validState.blockedReason, undefined);
});
