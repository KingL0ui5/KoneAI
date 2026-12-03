import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { quatOf, yawOf, type Pose, type RenderBody } from "@/lib/api";
import { useEnv } from "@/lib/warehouse/store";
import EnvironmentPanel, { ASSET_MIME } from "./EnvironmentPanel";
import { StageLayout } from "./EnvWorkspace";
import { primaryButton, Source } from "./ui";
import WarehouseViewport, { type DragHandlers, type Project, type View } from "./WarehouseViewport";

/** Stage 1: arrange the cell with the cursor. The arm is parked and inactive; nothing is simulated here. */
export default function EditStage() {
  const bundle = useEnv((s) => s.bundle)!;
  const ops = useEnv((s) => s.ops);
  const selected = useEnv((s) => s.selected);
  const select = useEnv((s) => s.select);
  const [view, setView] = useState<View>("cell");
  const [dragOver, setDragOver] = useState(false);
  const offsets = useRef<Record<string, [number, number]>>({});
  const project = useRef<Project | null>(null);
  const { scene } = bundle;

  const poseOf = useCallback(
    (instance: string): Pose | undefined => (instance === scene.robot.instance_id ? scene.robot.base_pose : scene.objects.find((o) => o.instance_id === instance)?.pose),
    [scene],
  );
  const object = scene.objects.find((o) => o.instance_id === selected);
  const isRobot = selected === scene.robot.instance_id;

  const handlers = useMemo<DragHandlers>(
    () => ({
      onDragMove: (body, at, start) => {
        offsets.current = { [body.instance]: [at[0] - start[0], at[1] - start[1]] };
      },
      onDragEnd: async (body, moved) => {
        select(body.instance);
        const pose = poseOf(body.instance);
        const d = offsets.current[body.instance];
        if (moved && pose && d) await ops([{ op: "move_object", target: body.instance, pose: { pos: [pose.pos[0] + d[0], pose.pos[1] + d[1], 0], quat: pose.quat } }]);
        offsets.current = {};
      },
    }),
    [ops, poseOf, select],
  );

  const rotate = useCallback(() => {
    const pose = selected && poseOf(selected);
    if (pose) void ops([{ op: "move_object", target: selected, pose: { pos: pose.pos, quat: quatOf(yawOf(pose.quat) + Math.PI / 2) } }]);
  }, [selected, poseOf, ops]);
  const removable = object && (object.kind === "item" || object.kind === "fixture");
  const remove = useCallback(() => {
    if (!removable) return;
    select(null);
    void ops([{ op: "remove_object", target: object.instance_id }]);
  }, [removable, object, ops, select]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea")) return;
      if (e.key === "Escape") select(null);
      if (e.key === "Delete" || e.key === "Backspace") remove();
      if (e.key === "r") rotate();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [select, remove, rotate]);

  const interactive = useCallback(() => true, []);
  const glow = useCallback((b: RenderBody) => b.instance === selected, [selected]);

  return (
    <StageLayout
      view={view}
      setView={setView}
      hint="Robot is parked and switched off · drag any piece to move it · R rotates · Delete removes · drag empty space to orbit"
      aside={<EnvironmentPanel />}
      footer={
        <a href={`/env/${scene.scene_id}/train`} className={primaryButton}>
          Continue to practice <span>→</span>
        </a>
      }
    >
      <div
        className={`h-full w-full ${dragOver ? "ring-2 ring-inset ring-accent" : ""}`}
        onDragOver={(e) => {
          if (!e.dataTransfer.types.includes(ASSET_MIME)) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = "copy";
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          const at = project.current?.(e.clientX, e.clientY);
          const asset_id = e.dataTransfer.getData(ASSET_MIME);
          if (at && asset_id) void ops([{ op: "add_object", asset_id, pose: { pos: [at[0], at[1], 0], quat: [1, 0, 0, 0] } }]);
        }}
      >
        <WarehouseViewport view={view} brief={scene.brief} manifest={bundle.render} offsets={offsets} handlers={handlers} interactive={interactive} glow={glow} project={project} onMiss={() => select(null)} />
      </div>

      {(object || isRobot) && (
        <div className="absolute right-3 top-3 w-64 rounded-[4px] bg-white/95 p-3 text-xs shadow-[0_0_0_1px_rgb(7_9_16/0.06)] backdrop-blur">
          <p className="text-sm font-medium">{isRobot ? "Robot arm" : object!.name}</p>
          {object && (
            <p className="mt-1 font-mono text-[11px] leading-relaxed text-ink/60">
              {object.size_m.map((v) => +(v * 100).toFixed(1)).join(" × ")} cm
              {object.kind === "item" && object.mass_kg != null && ` · ${+object.mass_kg.toPrecision(3)} kg`}
              <br />
              {object.source_url ? <Source s={object} /> : object.kind === "item" ? "estimated, not sourced" : "built-in piece"}
            </p>
          )}
          {isRobot && <p className="mt-1 text-[11px] text-ink/55">Parked and inactive. It starts working on the Live page, after practice.</p>}
          <div className="mt-2 flex gap-1">
            <button onClick={rotate} className="rounded-[3px] bg-ink/[0.06] px-2 py-1 hover:bg-ink/[0.1]">
              Rotate 90° <kbd className="opacity-50">R</kbd>
            </button>
            {removable && (
              <button onClick={remove} className="rounded-[3px] px-2 py-1 text-accent hover:bg-accent/10">
                Remove
              </button>
            )}
          </div>
        </div>
      )}
    </StageLayout>
  );
}
