import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type BodyState, type RenderBody, type RenderManifest, type Session, type SimStatus } from "@/lib/api";
import { useEnv } from "@/lib/warehouse/store";
import { StageLayout } from "./EnvWorkspace";
import { primaryButton, Row, Section, Spinner } from "./ui";
import WarehouseViewport, { type DragHandlers, type View } from "./WarehouseViewport";

const PHASES: Record<string, string> = {
  idle: "Waiting for something to shelve",
  pick: "Going for an item",
  carry: "Carrying to the shelf",
  place: "Setting it down",
  retreat: "Pulling back",
  full: "Shelf is full",
};

/** Stage 3: the tuned planner runs in MuJoCo on the backend; the browser draws streamed poses and sends cursor input back. */
export default function LiveStage() {
  const bundle = useEnv((s) => s.bundle)!;
  const { scene } = bundle;
  const [view, setView] = useState<View>("cell");
  const [manifest, setManifest] = useState<RenderManifest | null>(null);
  const [status, setStatus] = useState<SimStatus | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [problem, setProblem] = useState<{ needsPractice: boolean; text: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const live = useRef<BodyState | null>(null);
  const socket = useRef<WebSocket | null>(null);

  const send = useCallback((events: object[]) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify({ schema: "sim_input/v1", events }));
  }, []);

  useEffect(() => {
    let closed = false;
    let ws: WebSocket | undefined;
    setProblem(null);
    setManifest(null);
    api<Session>("/api/sessions", { scene_id: scene.scene_id })
      .then((s) => {
        if (closed) return;
        setSession(s);
        ws = new WebSocket(`${s.wss_url}?token=${s.token}`);
        socket.current = ws;
        let lastStatus = "";
        ws.onmessage = (ev) => {
          const msg = JSON.parse(ev.data);
          if (msg.schema === "render/v1") {
            live.current = msg.state;
            setManifest(msg);
          } else if (msg.schema === "sim_state/v1") {
            live.current = msg.bodies;
            const key = JSON.stringify(msg.status);
            if (key !== lastStatus) {
              lastStatus = key;
              setStatus(msg.status);
            }
          }
        };
        ws.onclose = () => !closed && setProblem({ needsPractice: false, text: "The live sim connection closed." });
      })
      .catch((e) => !closed && setProblem({ needsPractice: e instanceof ApiError && e.status === 409, text: e.message }));
    return () => {
      closed = true;
      ws?.close();
    };
  }, [scene.scene_id, attempt]);

  const handlers = useMemo<DragHandlers>(
    () => ({
      // Hold the item a little above where it was grabbed so it clears its neighbours.
      onDragMove: (body, at) => send([{ type: "drag", body: body.name, target_pos: [at[0], at[1], at[2] + 0.1] }]),
      onDragEnd: (body, moved, { shift, cameraDir }) => {
        if (moved) return send([{ type: "release", body: body.name }]);
        if (!shift) return;
        const n = Math.hypot(cameraDir[0], cameraDir[1]) || 1;
        send([{ type: "shove", body: body.name, dir: [cameraDir[0] / n, cameraDir[1] / n] }]);
      },
    }),
    [send],
  );
  const interactive = useCallback((b: RenderBody) => b.kind === "item", []);
  const glow = useCallback((b: RenderBody) => b.name === status?.held || (status?.dragging.includes(b.name) ?? false), [status]);

  const pallet = scene.objects.find((o) => o.kind === "pallet");
  const types = [...new Map(scene.objects.filter((o) => o.kind === "item").map((o) => [o.asset_id, o.name])).entries()];
  const spawn = (item_id: string) => send([{ type: "spawn", item_id, pos: [(pallet?.pose.pos[0] ?? 1.5) + (Math.random() - 0.5) * 0.3, (pallet?.pose.pos[1] ?? 0) + (Math.random() - 0.5) * 0.4, 1.5] }]);

  return (
    <StageLayout
      view={view}
      setView={setView}
      hint="Drag an item to move it, even out of the robot's grip · Shift-click an item to shove it · drag empty space to orbit"
      aside={
        <>
          <Section title="Robot">
            {status ? (
              <>
                <p className="text-sm">{PHASES[status.phase] ?? status.phase}</p>
                <Row k="On the shelf" v={`${status.items_shelved} of ${status.items_total}`} />
                <Row k="In the cup" v={status.held ?? "nothing"} />
                {status.shelf_full && <p className="text-[11px] text-accent">No free slot on the shelf. Drag an item off it to make room.</p>}
              </>
            ) : problem ? (
              <p className="text-sm text-accent">{problem.text}</p>
            ) : (
              <p className="text-sm text-ink/60">
                <Spinner /> Connecting to the sim…
              </p>
            )}
          </Section>

          <Section title="Mess with it">
            <p className="text-[11px] leading-relaxed text-ink/45">The planner re-reads every item's position 50 times a second, so it goes after whatever you move.</p>
            {types.map(([id, name]) => (
              <button key={id} disabled={!status} onClick={() => spawn(id)} className="flex w-full items-center justify-between rounded-[3px] bg-white px-3 py-2 text-sm shadow-[0_0_0_1px_rgb(7_9_16/0.06)] hover:shadow-[0_0_0_1px_rgb(255_79_46/0.5)] disabled:opacity-40">
                Drop in another {name} <span className="text-ink/40">+</span>
              </button>
            ))}
            <p className="text-[11px] text-ink/45">Two spares of each item are available per session.</p>
            <button disabled={!status} onClick={() => send([{ type: "reset" }])} className="rounded-[3px] bg-ink/[0.06] px-3 py-1.5 text-xs hover:bg-ink/[0.1] disabled:opacity-40">
              Reset the cell
            </button>
          </Section>

          <Section title="What is running">
            <p className="text-[11px] leading-relaxed text-ink/45">
              MuJoCo physics on the backend at 500 Hz, streamed as positions about 25 times a second. The robot is driven by the scripted motion planner tuned in practice runs{session ? ` (${session.policy.job_id})` : ""}. It is not a neural policy.
            </p>
            {session?.policy.stale && <p className="text-[11px] text-accent">The cell has changed since the last practice run, so these planner settings were tuned on an older layout.</p>}
            {session && <p className="font-mono text-[10px] text-ink/45">{Object.entries(session.policy.params).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>}
          </Section>
        </>
      }
      footer={
        problem?.needsPractice ? (
          <a href={`/env/${scene.scene_id}/train`} className={primaryButton}>
            Run practice first <span>→</span>
          </a>
        ) : problem ? (
          <button onClick={() => setAttempt((a) => a + 1)} className={primaryButton}>
            Reconnect <span>↻</span>
          </button>
        ) : (
          <a href={`/env/${scene.scene_id}/pack`} className={primaryButton}>
            Get the Robot Pack <span>→</span>
          </a>
        )
      }
    >
      <WarehouseViewport view={view} brief={scene.brief} manifest={manifest ?? bundle.render} live={manifest ? live : undefined} handlers={manifest ? handlers : undefined} interactive={interactive} glow={glow} />
    </StageLayout>
  );
}
