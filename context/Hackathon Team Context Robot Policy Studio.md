# Hackathon Team Context: Robot Policy Studio

Dec 3, 2026 · @Lok

## TL;DR

We are building a website where a small business describes its warehouse in plain words, sees a simulated copy of it with a custom robot doing their packing task, disturbs it live, then buys the parts and a trained "brain" to build the robot. Simulation, inference and training run on **Verda** GPUs. We have 5 to 6 hours.

- **Who it is for:** small warehouses and fulfilment operations packing small items (phone cases, cable reels, small boxes) at a packing station. Not heavy totes or pallets.
- **Novelty:** one generalised robot model. Every robot uses the **same motors and sensors**; only its **dimensions** change (3D-printed links in preset lengths). Because the motors never change, we measure and model them once, which closes part of the sim-to-real gap for every customer. On top sits the agent-integrated interface: a plain-language prompt becomes a simulated copy of the customer's warehouse, where the trained robot works and can be disturbed live.
- **Built on existing infrastructure:** an SO-101-class open-source arm (Feetech STS3215 servos, 3D-printed links), whose MuJoCo model already exists in MuJoCo Menagerie (`robotstudio_so101`); mjlab for training; Exploy for export; **Verda** for GPU compute.
- **Business model:** compute for hire, run on one rule: **raise profit, cut cost.** Prices are fixed by the value delivered. Our cost is Verda GPU time, which falls through dimension presets, reusing already-trained configurations, and fine-tuning instead of training from scratch. Payments go through **Creem**.
- **What is behind the paywall:** a **Robot Pack** containing the trained policy (preloaded for the controller, with an `.onnx` + ROS 2 export via RAI Institute's **Exploy** as a Pro option), a BOM with supplier links, build instructions, a calibration wizard and a simulation test report.
- **Search:** **Keenable** finds the spec sheets and builds the BOM: datasheets for the servo, camera and controller, plus supplier pages and prices. Every spec and BOM line cites its source and the date it was found.
- **MVP limits:** dimensions change; morphology, motors and sensors do not. Physics runs only at the packing station; the rest of the warehouse is scenery. The policy is trained ahead of time on randomised variations. Validation uses a fixed set of tests.
- **Third-party code and models:** open-source libraries, APIs and pre-trained models are allowed if properly credited. Each person adds what they use to a shared `CREDITS.md` (name, link, licence, what we use it for) as they go, not at the end.

## What the customer buys

The customer buys **a robot that does one specific job in their workshop, proven in a virtual copy of that workshop before they spend money on hardware**. The `.onnx` file and the GPU minutes are how we deliver it, not what we sell.

1. **A proven task.** For example, "pick parts from this bin into this tray". They watch it working in the browser, in their own layout, before paying.
2. **The parts list, and later a kit.** Standard servos, camera and controller (identical for every customer), plus printed links in their chosen lengths and build instructions generated from their design. For the hackathon this is a BOM with supplier links and printable files; a shipped box comes later.
3. **A brain that's ready to run.** The trained policy arrives ready for the controller, so they plug in and run. The `.onnx` + ROS 2 package is a Pro option for integrators; most customers never see those words.
4. **A calibration wizard** (below).
5. **A simulation test report.** For example, "passed 94 of 100 simulated runs, including heavier parts and shifted bins". It is never called a safety certificate.
6. **Retraining when things change** (a new part, a new layout). This is where compute for hire becomes recurring revenue.

### Calibration: how we bridge sim to real

We promise "works on first setup, after a 10-minute calibration", not zero-shot transfer. Four things make that realistic:

- **One motor model for everyone.** We measure the STS3215 servo once (friction, backlash, delay, torque limits). Every policy is trained against that measured model.
- **Training varies the real-world details**, such as print tolerances, servo play, lighting and object positions (domain randomisation).
- **A first-boot calibration wizard.** The robot moves through a few set poses to correct its joint offsets and camera position, then does one test pick.
- **A simpler vision problem.** Fiducial stickers (printed AprilTag markers) on bins and trays mean the camera only has to find markers, not recognise arbitrary objects. To the customer: "stick these labels on your bins".

If the test pick fails, the customer gets free retraining, or can record a few demonstrations by moving the arm by hand.

### Pricing: raise profit, cut cost

- **Dimension presets, not sliders.** For example, three lengths per link. Many customers land on a configuration we have already trained: no GPU cost, full price. It also keeps the printed parts and instructions to a small, tested set.
- **Never train from scratch.** Every paid job fine-tunes from a base policy, which takes minutes of GPU time, not hours.
- **Price by value, not compute.** "Trained for your layout: £X" stays fixed while our cost per job falls.
- **Hardware without stock.** Supplier or affiliate links first, dropshipping and print-on-demand later.
- **Creem products:** a one-off **Robot Pack**, an optional **Kit**, and a **retraining subscription or credit pack**. Creem acts as merchant of record and handles tax.

### How we describe it to a layman

**Headline:** *"See your robot do the job before you buy it."*

1. **Show us the job.** Describe your warehouse and what you pack, in plain words.
2. **Watch it practise.** Your robot practises thousands of times in a virtual copy of your workspace, and you see the result live.
3. **Get it in a box.** Parts, build instructions and a robot that already knows the job. Ten-minute setup.

**Analogy:** "A flight simulator for your robot. It learns in the simulator, then flies the real thing."

| Say | Not |
| --- | --- |
| your robot's brain | ONNX, policy |
| practice runs | RL training |
| virtual copy of your workspace | MJCF scene |
| test report | validation suite |
| setup check | sim-to-real calibration |

**Be honest about limits.** An "Is it right for me?" box on the landing page:

- **Good for:** light parts (vendor pages quote roughly 500 g payload for an SO-101-class arm; we must check this ourselves), tabletop tasks, repetitive picking and sorting.
- **Not for:** heavy boxes, sharp objects, or fast work right next to people.

Later, the ROI calculator puts it in their terms: "does about X hours of sorting a week; pays for itself in Y weeks at your wage rates".

## User flow and demo script

The demo goes from a plain-language prompt to a robot packing the customer's items in a simulated copy of their warehouse, which the presenter then disturbs live. It takes about 3 minutes. Four shortcuts make it feasible in 6 hours without changing what the audience sees:

1. **The AI doesn't generate the warehouse.** It fills in a form (`warehouse_brief/v1`), and ordinary code builds the warehouse from that form.
2. **Only one packing station has physics.** The rest of the warehouse is scenery.
3. **The robot isn't trained on stage.** It is trained beforehand on thousands of random variations, so it already handles whatever the user describes, within limits we state.
4. **Simulation and inference run on a Verda GPU machine**, which streams positions to the browser. The browser only draws the scene and sends drags back.

### Demo script

1. **Prompt (0:00).** "I run a 2,000 m² warehouse. We pack phone cases (15×8×2 cm), cable reels (10 cm across) and small boxes (12×10×6 cm) into shipping cartons."
2. **The AI reads it back (0:20).** A summary card lists floor area, items with sizes and estimated weights, and the task. One item is flagged, for example "40 cm boxes are too big for this robot, so they're left out."
3. **The warehouse appears (0:40).** A floor at their size with rows of shelving, then the camera flies into a packing station with our custom robot at a table.
4. **"Trained for your items" (1:00).** A short training curve, then the robot starts picking their items from a tote into a carton.
5. **Messing with it (1:30).** Drag an item away mid-pick and the robot goes after it. Drop new items into the tote and it keeps going. Push the carton and it adjusts where it places.
6. **The compute moment (2:00).** Show 16 to 64 copies of the packing station running at once on the GPU, each with different items and positions: "this is what we rent out: thousands of practice runs per minute."
7. **Robot Pack (2:15).** Parts list (servos, camera, controller, with Keenable-sourced specs and prices), printed parts, build steps, calibration wizard, then the Creem checkout.
8. **The numbers (2:45).** "Succeeds 9X% of the time normally and 8X% while being disturbed, across 1,000 simulated runs."

### How each part works

- **Prompt to warehouse.** The LLM fills `warehouse_brief/v1` using structured output, so it can't invent fields. A procedural generator builds walls scaled to the floor area, shelving rows drawn as instanced copies of one model (fast even for a large warehouse), and one packing station. Each item becomes a box or cylinder with its size and weight. Items outside the robot's limits (roughly 2 to 15 cm, and under what the servos can lift at the chosen link length) are rejected with a reason.
- **The custom robot.** An arm made only of standard parts: STS3215 servos, 3D-printed links, a USB camera and a controller board. It is built from modules (each joint is the same servo module, each link a printed part with a preset length), and one function turns the parts list into MuJoCo XML, so the robot and the BOM come from the same data. The joint layout starts from the Menagerie SO-101 model with changed link lengths: "custom dimensions, standard parts."
- **A robot that survives disturbances.** One general pick-and-place policy is trained ahead of time, varying item shape, size, weight and position, tote and carton positions, and link-length presets. Random pushes during training are what make the live dragging work: the policy reacts to what it sees at every step. On stage say "trained on thousands of variations that include your items"; the paid product adds a short extra training run on their exact setup. A saved training curve is fine if it is labelled as one.
- **The live loop on Verda.** The sim server runs the same mjlab environment used for training, with one environment, at 50 Hz, so observations are computed identically to training. It streams body positions over a secure WebSocket (`wss://`); the browser draws them with three.js and smooths motion between messages. Drags go back as forces or position changes. MuJoCo in the browser is dropped.

**Fallback plan for the robot's control (decide at 2:30 from the training curve, without debate):**

1. **Best:** the trained RL policy picks, places and handles disturbances.
2. **If training isn't good enough:** a scripted pick-and-place controller that re-plans from each item's current position every step, so it still reacts to dragging. Person 4 builds it in hours 1 to 2 regardless. Call it a "motion planner" on stage, not "trained AI".
3. **Last resort:** a recorded video of option 1 or 2, recorded by hour 5.

## System architecture

The live robot streams straight from a Verda GPU machine to the browser. Everything else (the prompt, payments, search, jobs) goes through one Python backend, and the browser never calls an outside service directly.

&#91;embedded content: system architecture · colour = owner\]

The backend hands the browser a short-lived token and a `wss://` address for each session; only then does the browser connect to Verda. Only the backend holds the Creem, Keenable and LLM keys. Each arrow carries one of the contracts in the next section.

## Data contracts

Everything that crosses between two people is one of the JSON files below, stored in a shared `contracts/` folder with one example file each. **Commit the examples in the first 30 minutes**, so everyone can build against mock data straight away and swap in the real thing later.

**Global conventions (non-negotiable):**

- Units are SI: metres, kilograms, seconds, radians, newtons.
- Coordinates follow MuJoCo: **z is up**, quaternions are `[w, x, y, z]`. three.js is y-up with `[x, y, z, w]`; the conversion happens **only** inside the renderer (Person 1).
- IDs are `snake_case` strings. Timestamps are ISO 8601 in UTC. Money is in GBP pence as an integer (avoids rounding).
- **One scene compiler.** A single Python function `scene_to_mjcf(scene) -> xml` (Person 1) turns the packing station into MuJoCo XML. The Verda sim server and training both use its output, so they can never disagree. Warehouse scenery is never compiled to MJCF; it is drawn in three.js only.
- Every file carries `"schema": "<name>/v1"`. Change a contract by bumping the version and telling the team.

| Contract | Producer | Consumers | Needed by |
| --- | --- | --- | --- |
| `warehouse_brief/v1`: what the AI understood from the prompt | Agent | Person 1 (generator), website (brief card) | 0:30 |
| `asset/v1`: one asset's presets, fixed parts and specs | Person 1 | Agent, website, RL | 0:30 |
| `scene/v1`: the packing station plus scenery layout | Person 1 (generator), edited by Agent | Person 1 (compiler, renderer), RL | 0:30 |
| `actuator_model/v1`: the measured servo model shared by every robot | Person 4 (with Person 1's datasheet lookups) | RL, sim server | 1:00 |
| `scene_op/v1`: one change the agent makes | Agent | Website, Person 1 | 1:00 |
| `policy_template/v1`: a reusable task policy | RL (with Agent) | Agent, website | 1:00 |
| `session/v1`: a live sim session and its access token | Website (backend) and Person 4 (sim server) | Browser | 2:00 |
| `sim_state/v1`: body positions streamed from Verda, about 30 per second | Person 4 (sim server) | Person 1 (renderer) | 2:00 |
| `sim_input/v1`: drags, pushes and spawned items from the browser | Person 1 (renderer) | Person 4 (sim server) | 2:00 |
| `quote/v1`: price, time and cache hit | Person 1 (pricing) | Website, Creem checkout | 2:00 |
| `job/v1`: a paid training job | Website (backend) | RL | 2:00 |
| `progress/v1`: live training events | RL | Website | 2:30 |
| `bom/v1`: bill of materials built from Keenable results | Person 1 | Website, export | 3:00 |
| `validation_report/v1`: test results, including under disturbance | RL | Website, export | 3:30 |
| `calibration/v1`: output of the setup wizard on a real robot | Person 4 (wizard script) | The controller at runtime | 4:00 |
| `export/v1`: the Robot Pack download | RL (onnx) and Website (zip) | The customer | 4:00 |

**`asset/v1`** (the arm; link lengths are **presets**, not free values, so trained configurations can be reused; motors and sensors are fixed). Lengths below are placeholders: take the real ones from the Menagerie model.

```json
{
  "schema": "asset/v1",
  "asset_id": "arm_so101_class",
  "category": "robot_arm",
  "mjcf_template": "assets/so101/so101.xml",
  "base_model": "mujoco_menagerie/robotstudio_so101",
  "params": {
    "upper_arm_length": {"value": 0.11, "options": [0.11, 0.15, 0.19], "unit": "m"},
    "forearm_length": {"value": 0.13, "options": [0.13, 0.17, 0.21], "unit": "m"}
  },
  "fixed": {"actuator_model": "sts3215_v1", "camera": "cam_usb_generic", "controller": "controller_generic"},
  "printed_parts": [
    {"part": "upper_arm_link", "stl_template": "assets/so101/upper_arm.scad", "length_param": "upper_arm_length"}
  ],
  "spec": {
    "payload": {"value": 0.5, "unit": "kg", "confidence": "vendor page, unverified", "source_url": "https://...", "retrieved_at": "2026-12-03T10:00:00Z"}
  }
}
```

**`scene/v1`**:

```json
{
  "schema": "scene/v1",
  "scene_id": "scene_7f3a",
  "revision": 12,
  "robot": {"instance_id": "robot_0", "asset_id": "arm_so101_class", "params": {"upper_arm_length": 0.15, "forearm_length": 0.13}, "base_pose": {"pos": [0, 0, 0.75], "quat": [1, 0, 0, 0]}},
  "objects": [
    {"instance_id": "table_0", "asset_id": "table_120x60", "pose": {"pos": [0, 0, 0], "quat": [1, 0, 0, 0]}, "params": {}},
    {"instance_id": "bin_0", "asset_id": "parts_bin_small", "pose": {"pos": [0.25, 0.1, 0.75], "quat": [1, 0, 0, 0]}, "params": {"fiducial_id": 3}},
    {"instance_id": "part_0", "asset_id": "part_m6_bracket", "pose": {"pos": [0.25, 0.1, 0.8], "quat": [1, 0, 0, 0]}, "params": {"mass": 0.05}}
  ],
  "zones": [{"zone_id": "kitting_tray", "pos": [0.2, -0.2, 0.76], "size": [0.15, 0.1, 0.03], "fiducial_id": 7}],
  "task": {"template_id": "pick_place_v1", "params": {"pick_object": "part_0", "place_zone": "kitting_tray"}}
}
```

`revision` goes up by one on every change. The website and the agent send their revision with every change and the server rejects stale ones, so two people never overwrite each other.

**`actuator_model/v1`** (one file, used by the browser sim and every training run; this is where our sim-to-real work lives). Fill in the values from the datasheet Keenable finds, then refine them with a bench test if there is time:

```json
{
  "schema": "actuator_model/v1",
  "actuator_id": "sts3215_v1",
  "stall_torque_nm": null,
  "max_speed_rad_s": null,
  "gear_backlash_rad": null,
  "control_latency_s": null,
  "position_gain": null,
  "randomisation": {"backlash_scale": [0.5, 1.5], "latency_s": [0.0, 0.03], "link_length_tolerance_m": [-0.001, 0.001]},
  "sources": [{"field": "stall_torque_nm", "source_url": "https://...", "retrieved_at": "2026-12-03T10:00:00Z"}]
}
```

**`scene_op/v1`** (the only way the agent changes anything; the server checks every robot parameter is one of the asset's `options` before applying it):

```json
{
  "schema": "scene_op/v1",
  "base_revision": 12,
  "ops": [
    {"op": "move_object", "target": "bin_0", "pose": {"pos": [0.25, 0.1, 1.05], "quat": [1, 0, 0, 0]}, "reason": "user moved bin to top shelf"},
    {"op": "set_param", "target": "robot_0", "param": "upper_arm_length", "value": 0.19, "reason": "0.15 m cannot reach the new bin height; torque at 0.19 m is within the servo limit", "source_url": "https://..."}
  ]
}
```

Allowed `op` values: `add_object`, `remove_object`, `move_object`, `set_param`, `set_asset`, `set_task`, `set_task_param`.

**`policy_template/v1`**:

```json
{
  "schema": "policy_template/v1",
  "template_id": "pick_place_v1",
  "robot_categories": ["robot_arm"],
  "params_schema": {
    "pick_object": {"type": "instance_ref"},
    "place_zone": {"type": "zone_ref"},
    "episode_s": {"type": "number", "default": 10, "min": 5, "max": 30}
  },
  "observations": ["joint_pos", "joint_vel", "ee_pos", "object_pos", "goal_pos", "gripper_state"],
  "actions": {"type": "joint_position_delta", "control_hz": 50},
  "success": "object inside place_zone for 1.0 s",
  "validation_suite": "pick_place_suite_v1"
}
```

**`quote/v1`** and **`job/v1`**:

```json
{"schema": "quote/v1", "quote_id": "q_91c2", "scene_id": "scene_7f3a", "scene_revision": 12, "template_id": "pick_place_v1", "config_hash": "so101_u019_f013_pick_place_v1", "cache_hit": false, "gpu_type": "A100", "est_gpu_minutes": 15, "price_pence": 4900, "creem_product_id": "prod_...", "expires_at": "2026-12-03T14:00:00Z"}
```

```json
{"schema": "job/v1", "job_id": "job_5d10", "quote_id": "q_91c2", "status": "queued", "scene": {"...full scene/v1 snapshot...": true}, "mjcf_sha256": "...", "template_id": "pick_place_v1", "hyperparams": {"num_envs": 2048, "total_steps": 20000000, "seed": 0}, "payment": {"creem_checkout_id": "ch_...", "status": "paid"}}
```

`status` values: `awaiting_payment`, `queued`, `running`, `validating`, `exporting`, `done`, `failed`. A job is created as `awaiting_payment` and only moves to `queued` after the Creem webhook confirms payment. The scene is frozen into the job as a full copy, so later edits never change a running job.

**`progress/v1`** (one event every few seconds over a WebSocket or server-sent events):

```json
{"schema": "progress/v1", "job_id": "job_5d10", "t": "2026-12-03T13:05:00Z", "step": 4000000, "mean_reward": 12.4, "success_rate": 0.41, "gpu_seconds": 610, "preview_checkpoint_url": null}
```

**`validation_report/v1`**:

```json
{
  "schema": "validation_report/v1",
  "job_id": "job_5d10",
  "suite": "pick_place_suite_v1",
  "episodes_per_test": 100,
  "tests": [
    {"test_id": "nominal", "metric": "success_rate", "value": 0.94, "threshold": 0.85, "pass": true},
    {"test_id": "tote_mass_plus_20pct", "metric": "success_rate", "value": 0.81, "threshold": 0.75, "pass": true},
    {"test_id": "joint_limit_violations", "metric": "count", "value": 0, "threshold": 0, "pass": true}
  ],
  "overall_pass": true
}
```

**`bom/v1`**:

```json
{"schema": "bom/v1", "scene_id": "scene_7f3a", "scene_revision": 12, "currency": "GBP", "lines": [
  {"line": 1, "part": "Feetech STS3215 servo", "qty": 6, "unit_price_pence": null, "price_confidence": "listed", "supplier": "...", "source_url": "https://...", "datasheet_url": "https://...", "retrieved_at": "2026-12-03T10:00:00Z"},
  {"line": 2, "part": "Servo controller board", "qty": 1, "unit_price_pence": null, "price_confidence": "listed", "supplier": "...", "source_url": "https://...", "retrieved_at": "2026-12-03T10:00:00Z"},
  {"line": 3, "part": "Upper arm link, 0.19 m (3D-printed)", "qty": 1, "unit_price_pence": null, "price_confidence": "estimate", "supplier": "print-on-demand or self-print", "stl": "upper_arm_0190.stl"}
], "total_pence": null}
```

`price_confidence` is one of `listed`, `reseller`, `estimate`. Every line except printed parts must have a `source_url` from Keenable.

**`export/v1`** (the Robot Pack zip): `policy.onnx` (Exploy export, includes observation and action processing), `policy_meta.json` (joint order, control rate in Hz, observation and action names), `robot.xml` (the compiled MJCF), `printed_parts/` (STL files in the chosen lengths), `build_instructions.md`, `bom.csv` and `bom.json`, `validation_report.json`, `calibrate.py` (the setup wizard), and a `README.md` covering assembly, calibration and loading the policy with Exploy's ROS 2 controller.

**`calibration/v1`** (written by the wizard on the customer's robot, read by the controller at start-up):

```json
{
  "schema": "calibration/v1",
  "robot_id": "robot_0",
  "actuator_model": "sts3215_v1",
  "joint_offsets_rad": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
  "camera_extrinsics": {"pos": [0.0, 0.0, 0.0], "quat": [1, 0, 0, 0]},
  "fiducials_seen": [3, 7],
  "test_pick": {"attempts": 3, "successes": 3, "pass": true},
  "created_at": "2026-12-03T15:00:00Z"
}
```

**`warehouse_brief/v1`** (the LLM's only output from the prompt, produced with structured output; the user can edit it on the brief card):

```json
{
  "schema": "warehouse_brief/v1",
  "floor_area_m2": 2000,
  "aisles": 8,
  "shelf_rows_per_aisle": 2,
  "items": [
    {"item_id": "phone_case", "shape": "box", "size_m": [0.15, 0.08, 0.02], "mass_kg": 0.05, "mass_estimated": true, "accepted": true},
    {"item_id": "cable_reel", "shape": "cylinder", "size_m": [0.10, 0.10, 0.04], "mass_kg": 0.2, "mass_estimated": true, "accepted": true},
    {"item_id": "large_box", "shape": "box", "size_m": [0.40, 0.30, 0.30], "mass_kg": 3.0, "mass_estimated": true, "accepted": false, "reject_reason": "larger than the 15 cm item limit"}
  ],
  "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"},
  "assumptions": ["masses estimated from typical items", "one packing station shown"]
}
```

**`session/v1`** (returned by the backend when the warehouse view opens):

```json
{"schema": "session/v1", "session_id": "sess_4b21", "scene_id": "scene_7f3a", "scene_revision": 12, "wss_url": "wss://sim.example.dev/ws/sess_4b21", "token": "short-lived-token", "expires_at": "2026-12-03T16:00:00Z", "policy": "pick_place_general_v3"}
```

**`sim_state/v1`** (Verda to browser, about 30 messages a second; positions only, never video):

```json
{"schema": "sim_state/v1", "session_id": "sess_4b21", "t": 12.34, "bodies": {"robot_0/link_1": {"pos": [0.0, 0.0, 0.8], "quat": [1, 0, 0, 0]}, "part_0": {"pos": [0.25, 0.1, 0.8], "quat": [1, 0, 0, 0]}}, "status": {"phase": "grasping", "items_packed": 3}}
```

**`sim_input/v1`** (browser to Verda):

```json
{"schema": "sim_input/v1", "session_id": "sess_4b21", "events": [{"type": "drag", "body": "part_0", "target_pos": [0.3, 0.0, 0.8]}, {"type": "spawn", "item_id": "cable_reel", "pos": [0.25, 0.1, 0.9]}, {"type": "push", "body": "carton_0", "force": [5, 0, 0], "duration_s": 0.2}]}
```

## Who does what

Each person owns a vertical slice and builds against the example contract files first, so nobody waits on anybody before hour 2.

|  | Person 1: Sim, search, pricing | Person 2: Website and backend | Person 3: Agent | Person 4: RL, GPU, Verda |
| --- | --- | --- | --- | --- |
| **Must work by 5:00** | Warehouse generator from the brief; three.js renderer drawing `sim_state/v1` and sending drags; `scene_to_mjcf` for the packing station; parts list and BOM from Keenable | Three pages (prompt, warehouse, Robot Pack); session tokens and `wss://` with TLS; Creem checkout and webhook; job queue; Robot Pack zip | Prompt to `warehouse_brief/v1` with size and weight checks; editable brief card; follow-up chat ("add a second tote"); template choice | Verda machine set up; scripted fallback controller (hours 1 to 2); general policy trained with randomisation (start by 0:30); live sim server; 1,000-run test numbers; parallel grid for the compute moment |
| **Stretch** | Item meshes, lighting, camera fly-in | Accounts, saved projects | The agent picks link lengths to suit the items | Exploy export in the Robot Pack; on-stage fine-tune |
| **Needs from** | Person 3: the brief. Person 4: `sim_state/v1` stream and the motor model values | Person 4: sim server session API and job runner. Person 1: quote | Person 1: asset presets and Keenable wrapper. Person 4: template list and servo torque limit | Person 1: compiled MJCF. Person 2: `job/v1` and session requests |
| **Gives to** | Everyone: the scene and the renderer; sourced specs and BOM | Everyone: the shared API and pages | Person 1: the brief. Person 2: scene changes | Person 1: the live stream. Person 2: progress, reports, files |
| **First hour** | Render the Menagerie SO-101 model and one table in three.js from a hand-written `sim_state/v1`; first Keenable search for the STS3215 datasheet | Repo, Next.js shell, FastAPI skeleton, Creem test products (Robot Pack, retrain credits) | Structured-output call turning the demo prompt into a valid brief | Verda machine up; mjlab and Exploy installed; a stock reach task training on the SO-101 model; one env stepping in real time |

**Suggested stack** (decide in the first 15 minutes, then don't revisit): Next.js frontend with three.js; one Python FastAPI backend (Keenable's Python SDK, Creem calls and the agent all live comfortably in Python); SQLite or a JSON file store; one LLM with structured output and tool calling; **one on-demand Verda GPU machine** (not spot, which can be taken away mid-demo) running mjlab for training, the live sim server and validation. mjlab, because Exploy supports it directly.

**Watch Person 1's load.** Dropping MuJoCo in the browser lightens it, but the generator, renderer and BOM all sit on the critical path. Person 3 takes the datasheet-to-spec-card extraction from Keenable results, and Person 4 owns the motor model and the sim server.

## Timeline and dependencies

Two integration checks, at 2:00 and 3:30, catch contract mismatches while there is still time to fix them. At 2:30 Person 4 decides between the RL policy and the scripted fallback, and nothing new starts after 5:00.

&#91;embedded content: 6-hour plan · four owners, two sync points\]

The critical path is Person 4's general policy, which must start training on Verda by 0:30, and Person 4's live sim server, which Person 1's renderer depends on. Person 1 can build the renderer against a hand-written `sim_state/v1` file until the server is up. Each check has a pass test:

1. **0:30, contracts in:** every example JSON file is committed and each person's code loads it. The Verda machine is up and training has started.
2. **2:00, sync 1:** the demo prompt becomes a valid brief, the generator builds the warehouse, and the browser draws the packing station from a stream (real or recorded).
3. **2:30, decision:** RL policy or scripted fallback, based on the training curve.
4. **3:30, sync 2:** the browser connects to the live Verda sim with a token over `wss://`, a drag moves an item and the robot reacts; separately, quote → Creem test payment → webhook → job queued.
5. **5:00, freeze:** the full demo runs twice without help, from the venue's network, and the backup video is recorded.

## Holes in the plan

The biggest risk is whether a general pick-and-place policy is good enough in time; the scripted fallback means the demo runs either way. The second is the live link to Verda (TLS, tokens, venue network), which needs testing early.

| Hole | Why it matters | Proposed fix | Owner |
| --- | --- | --- | --- |
| RL training time | A general pick-and-place policy can take hours of GPU time and may not converge in time | Start training on Verda by 0:30 with heavy randomisation and random pushes; decide at 2:30 between RL and the scripted fallback | Person 4 |
| Single env in real time | mjlab is built for many parallel envs on the GPU; one env at 50 Hz may be awkward or slow | Check in hour 1. If it is, run plain MuJoCo on the Verda machine's CPU with the same observation code | Person 4 |
| Browser blocks insecure WebSockets | An `https` site cannot open `ws://` | Give the Verda machine TLS (a Cloudflare Tunnel, or Caddy with a domain) so the browser uses `wss://` | Person 2 |
| Open port on a GPU machine | Anyone could connect and use our GPU | The backend issues a short-lived token per session; the sim server rejects connections without one | Person 2 |
| Network delay to Verda | Drags feel laggy if the round trip is long; Verda's data-centre locations are not yet confirmed (I believe the Nordics) | Stream positions only (roughly 25 KB/s); smooth motion in the browser; test from the venue's Wi-Fi | Person 1 |
| Venue Wi-Fi fails | No live demo | Phone hotspot as backup, plus the recorded video | Everyone |
| Several judges at once | Each session is a sim process on one machine | Cap at about 4 sessions; extra visitors watch a shared session | Person 4 |
| GPU cost | On-demand GPUs bill by the hour (third-party sites quote roughly $3.6 to $3.8/h for an H100; check Verda's pricing page) | Start the machine at hour 0, stop it after the demo; checkpoint often | Person 4 |
| Prompts outside the envelope | Users will describe items the robot cannot handle | The brief marks them `accepted: false` with a reason; the demo prompt is fixed and rehearsed | Person 3 |
| Motor model accuracy | The sim-to-real claim rests on the STS3215 model matching the real servo | Start from Keenable-sourced datasheet values, randomise the uncertain ones, and say "bench-measured" only once someone has measured one | Persons 4 and 1 |
| Exploy only exports mjlab or Isaac Lab tasks | Templates written outside mjlab cannot be exported as one ONNX file | Write every template as an mjlab task from the start | Person 4 |
| Changing link lengths changes the load | Longer links mean more torque on the shoulder servo and a lower payload | The agent checks static torque at each preset against the servo limit; the spec card shows the reduced payload | Person 3 |
| Payload is small | Vendor pages quote roughly 500 g for SO-101-class arms (unverified) | Market small items only and state the limit on the landing page | Everyone |
| Model licence | We ship a modified MuJoCo model in every Robot Pack | Check the licence of the Menagerie SO-101 model and the SO-101 hardware files; list them in `CREDITS.md` | Person 1 |
| Datasheet numbers from search | An LLM pulling numbers from pages and PDFs can make mistakes | Every spec keeps its `source_url`, and the user confirms it on the spec card | Persons 1 and 3 |
| BOM prices go stale | Prices change and vary by supplier | Store `retrieved_at` and `price_confidence` per line; show "prices as of" | Person 1 |
| Creem billing model | We found no metered billing in Creem's docs | Sell fixed products: Robot Pack, optional Kit, retraining credits. Test mode only | Person 2 |
| Webhooks need a public URL | Creem cannot reach `localhost` | Deploy the backend early or use a tunnel | Person 2 |
| Failed or bad training | A customer pays and the policy fails validation | Release the Robot Pack only if validation passes; otherwise return the credits | Persons 2 and 4 |
| Calibration is only a stub | No real robot at the hackathon | Build the wizard steps and `calibration/v1`, test against the simulator, say so in the pitch | Person 4 |
| "Ready for a real robot" claim | Real hardware is untested | Say "simulation-validated, with a setup check", not "certified"; add a safety note | Everyone |
| Secrets | Creem, Keenable, LLM and Verda keys in frontend code leak | All keys live in the backend `.env`; the browser only gets short-lived session tokens | Person 2 |
| Measurable results | Judges want numbers | Show success rate under nominal conditions and under disturbance, across 1,000 runs | Person 4 |

**Decide in the first 15 minutes:**

- [ ] Verda instance type (GPU model, region) and who pays for it
- [ ] The exact demo prompt and its item list, rehearsed
- [ ] The link-length presets and which ones we pre-train for the demo
- [ ] Robot Pack, Kit and retraining prices for Creem
- [ ] TLS approach for the Verda machine, backend host for webhooks, and the repo layout with `contracts/`
- [ ] Who presents, and who records the backup video

**Cut list, in this order, if we fall behind:** on-stage fine-tuning (use the saved run) → the parallel grid moment → follow-up chat edits (keep the brief card) → item meshes and camera fly-in (keep plain shapes) → live Keenable lookups during the demo (pre-fetch them) → BOM prices (keep parts and sources, drop totals). Never cut the live disturbance or the paid Robot Pack: they are the product.

## Later: pricing based on ROI

Not in the 6-hour build. Leave room for it by keeping `quote/v1` as the only place prices are calculated, so ROI pricing later replaces one function.

The idea is to price a job against the labour it would save, not only the GPU minutes it uses. A rough model:

```latex
\text{annual saving} = \text{hours of manual handling per year} \times \text{loaded hourly wage} \times \text{automatable share} - \text{robot running cost}
```

```latex
\text{payback (months)} = \frac{\text{BOM total} + \text{integration cost} + \text{our price}}{\text{annual saving} / 12}
```

Our price could then be a small share of the first year's saving, with a floor at our GPU cost plus margin. The inputs (picks per hour, shifts, local wages) would come from a short form, and Keenable could look up regional wage data with sources. Add `roi` fields to `quote/v1` (`annual_saving_pence`, `payback_months`, `wage_source_url`) when this is built.

## Sources

- [Verda (formerly DataCrunch)](https://www.verda.com): [FAQ](https://verda.com/faq), [GPU instances](https://verda.com/gpu-instances), [serverless containers](https://verda.com/serverless-containers)
- [Verda GPU pricing 2026 (Spheron, third-party)](https://www.spheron.network/blog/verda-gpu-pricing-2026-h100-and-b200-cost-vs-spheron/) and [Runpod vs DataCrunch/Verda (competitor's comparison)](https://www.runpod.io/articles/comparison/runpod-vs-datacrunch-verda)
- [Exploy repository (RAI Institute)](https://github.com/rai-opensource/exploy): exports mjlab and Isaac Lab environments and policies to one ONNX file, with a C++ ONNX Runtime controller and ROS 2 packages
- [Introducing Exploy (RAI Institute blog)](https://rai-inst.com/resources/blog/introducing-exploy-simplifying-rl-policy-deployment-in-autonomous-robotics/)
- [mjlab](https://github.com/mujocolab/mjlab)
- [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie): includes `robotstudio_so101` and `trs_so_arm100`
- [SO-101 in the LeRobot docs (Hugging Face)](https://huggingface.co/docs/lerobot/so101): bill of materials, print files and assembly
- [SO-101 technical specifications (vendor page, unverified)](https://www.roboticscenter.ai/en/hardware/so-101/specs): about 500 g payload, STS3215 servos
- [Keenable docs](https://docs.keenable.ai/llms.txt) and [search reference](https://docs.keenable.ai/reference/search)
- [Creem: create checkout](https://docs.creem.io/api-reference/endpoint/create-checkout.md), [checkout API](https://docs.creem.io/features/checkout/checkout-api), [subscriptions](https://docs.creem.io/learn/billing/subscription)
- [SimulaAI repository](https://github.com/abhichavali/SimulaAI): earlier hackathon project with a Next.js frontend and FastAPI backend
