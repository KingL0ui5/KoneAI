# Contracts

Example JSON for the payloads exchanged between the backend (`services/api`) and the web app (`apps/web`).
The pydantic models in `services/api/app/contracts.py` are the source of truth; these files are examples.

## Conventions

- SI units throughout (metres, kilograms, seconds, newtons).
- MuJoCo coordinates: z is up.
- Quaternions are `[w, x, y, z]`.
- An object's pose gives the bottom-centre of the object.

## Example files

| File | Schema | Produced by | Consumed by | Origin of the example |
| --- | --- | --- | --- | --- |
| `scene.v1.json` | `scene/v1` | `POST /api/scenes`, `GET /api/scenes/{id}`, `POST /api/scenes/{id}/ops` (as `scene` in the response bundle) | Web environment editor; backend scene compiler | Captured from the running backend |
| `warehouse_brief.v1.json` | `warehouse_brief/v1` | `POST /api/scenes` (as `scene.brief`); items updated by `POST /api/scenes/{id}/items/{item_id}/lookup` | Web brief and item panels; backend scene compiler | Captured (it is `scene.brief` of the scene above) |
| `render.v1.json` | `render/v1` | `POST /api/scenes` and the other scene routes (as `render` in the bundle); sent once when `/ws/{session_id}` opens | Web 3D viewport | Captured from the running backend |
| `scene_op.v1.json` | `scene_op/v1` | Web environment editor | `POST /api/scenes/{id}/ops` | Written by hand |
| `sim_input.v1.json` | `sim_input/v1` | Web live sim page | WebSocket `/ws/{session_id}` | Written by hand |

The captured examples come from this prompt, with placeholder API keys (so `parsed_by` is `rules` and the item lookups are still `pending`):

> A 900 m2 warehouse. We shelve shipping cartons (40x30x25 cm) and 3 kg cable reels from pallets.

## Routes

| Route | Purpose | Contracts |
| --- | --- | --- |
| `POST /api/scenes` | Create a scene from a prompt | Returns a bundle `{scene, render, robot, ...}` |
| `GET /api/scenes/{id}` | Fetch a scene | Same bundle |
| `POST /api/scenes/{id}/ops` | Edit a scene | Takes `scene_op/v1`; 409 when `base_revision` is stale |
| `POST /api/scenes/{id}/items/{item_id}/lookup` | Keenable lookup of an item's size and weight | Updates the item in `scene.brief` |
| `POST /api/scenes/{id}/assets` | Add a Keenable-sourced palette piece | |
| `POST /api/scenes/{id}/bom` | Bill of materials | |
| `POST /api/jobs`, `GET /api/jobs/{id}` | Practice runs | `job/v1`, with `progress/v1` events and a `validation_report/v1` |
| `POST /api/sessions` | Open a live sim session | `session/v1` |
| WebSocket `/ws/{session_id}?token=...` | Live sim | Server sends `render/v1` once, then `sim_state/v1` about 25 times a second; client sends `sim_input/v1` |
| `POST /api/checkout` | Start a Creem checkout | |
| `POST /api/webhooks/creem` | Creem webhook | |
| `GET /api/scenes/{id}/pack.zip` | Download the Robot Pack | |

There are no example files yet for `job/v1`, `progress/v1`, `validation_report/v1`, `session/v1` or `sim_state/v1`.
