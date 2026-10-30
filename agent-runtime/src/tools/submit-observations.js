import { Type } from "@earendil-works/pi-ai";

/**
 * The submit tool's parameters embed the element's own observation schema, so the model sees exact fields.
 * Pydantic puts enums and nested models under $defs with refs like "#/$defs/Kind". Those refs are
 * resolved from the root of the tool parameters, so $defs moves up to that root.
 */
export function definitionFor(schema) {
  const { $defs, ...values } = schema;
  const parameters = Type.Object({
    observations: Type.Array(
      Type.Object({
        storey: Type.Optional(Type.String({ description: "A storey name from read_project" })),
        geometry: Type.Optional(
          Type.Object({
            page_id: Type.String(),
            bbox: Type.Array(Type.Number(), { minItems: 4, maxItems: 4 }),
          }),
        ),
        values: Type.Unsafe(values),
      }),
    ),
    no_elements_found: Type.Optional(
      Type.Boolean({
        description:
          "Set to true if the selected page/box genuinely contains no suitable elements of this type (e.g. the sheet is a column or wall layout with no slab).",
      }),
    ),
    reason: Type.Optional(
      Type.String({
        description:
          "Explanation when no elements are found on the page/box (e.g. 'Page 1 is a column and wall arrangement sheet with no slab elements').",
      }),
    ),
    replace_storeys: Type.Optional(
      Type.Array(Type.String(), {
        description:
          "Required to clear prior observations after no_elements_found: the explicit storey names this empty result applies to.",
      }),
    ),
  });
  return {
    name: "submit_observations",
    description:
      "Submit everything you read, once. Each observation has a storey name, optionally the box it came from, " +
      "and values that follow the element schema. All values in metres. If the selected drawing sheet/box genuinely contains " +
      "no elements of this element type, submit empty observations with no_elements_found: true and a clear reason.",
    parameters: $defs ? { ...parameters, $defs } : parameters,
  };
}

export async function run({ observations, no_elements_found, reason, replace_storeys }, { backend, request, state }) {
  if (state.accepted) {
    return { content: [{ type: "text", text: "Already saved. Do not submit again." }], isError: false };
  }
  if (!observations || observations.length === 0) {
    if (no_elements_found || (typeof reason === "string" && reason.trim().length > 0)) {
      const target = (request.page_id && request.bbox)
        ? { page_id: request.page_id, bbox: request.bbox }
        : null;
      if (backend && typeof backend.submitObservations === "function") {
        const result = await backend.submitObservations(
          request.project_id,
          request.element,
          request.frame_version,
          [],
          target,
          true,
          reason,
          replace_storeys,
        );
        if (!result.ok) {
          state.failedSubmits += 1;
          return {
            content: [{ type: "text", text: `Nothing was saved. ${JSON.stringify(result.errors ?? [], null, 2)}` }],
            isError: true,
          };
        }
      }
      state.accepted = [];
      state.reason = reason || "Selected page contains no suitable elements of this type.";
      return {
        content: [
          {
            type: "text",
            text: `Reported no suitable ${request.element} elements on target page: ${state.reason}`,
          },
        ],
        isError: false,
      };
    }
    state.failedSubmits += 1;
    return {
      content: [
        {
          type: "text",
          text:
            "No observations were submitted. If the selected drawing sheet or boxed region genuinely contains no suitable elements of this type, " +
            "call submit_observations with observations: [], no_elements_found: true, and a clear reason explaining why. " +
            "Otherwise, if required dimensions (such as slab thickness, depth, or propping height) are not shown inside the boxed plan area, " +
            "call read_vectors on the page without bounding box coordinates (leave out x0, y0, x1, y1) to inspect General Notes, " +
            "schedules, and drawing annotations across the full sheet before submitting.",
        },
      ],
      isError: true,
    };
  }
  const target = (request.page_id && request.bbox)
    ? { page_id: request.page_id, bbox: request.bbox }
    : null;

  const result = await backend.submitObservations(
    request.project_id,
    request.element,
    request.frame_version,
    observations,
    target,
  );
  if (result.ok && result.ids.length > 0) {
    state.accepted = result.ids;
    return { content: [{ type: "text", text: `Saved ${result.ids.length} observation(s).` }], isError: false };
  }
  state.failedSubmits += 1;
  return {
    content: [
      {
        type: "text",
        text: `Nothing was saved. Fix these problems and submit all observations again:\n${JSON.stringify(result.errors ?? [], null, 2)}`,
      },
    ],
    isError: true,
  };
}
