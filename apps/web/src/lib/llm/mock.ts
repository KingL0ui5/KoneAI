import type { GeneratedAsset, SceneAction, SceneSummary } from "@/lib/scene/actions";
import { PROP_LIBRARY } from "@/lib/scene/library";
import type { RobotTemplate } from "@/lib/scene/types";

const ROBOT_WORDS: [RegExp, RobotTemplate][] = [
  [/quadruped|dog|legged|four.?leg|spot|animal/, "quadruped"],
  [/arm|manipulat|gripper|pick|grasp/, "arm"],
  [/humanoid|biped|human|person|walker/, "humanoid"],
  [/hopper|hop|jump/, "hopper"],
];

const PROP_WORDS: [RegExp, keyof typeof PROP_LIBRARY][] = [
  [/stair|step|climb/, "stairs"],
  [/ramp|slope|incline/, "ramp"],
  [/wall|barrier/, "wall"],
  [/table|desk/, "table"],
  [/ball|sphere/, "ball"],
  [/box|crate|cube|block/, "crate"],
  [/pillar|pole|column|obstacle/, "pillar"],
];

const COLORS: Record<string, string> = {
  red: "#ef4444", orange: "#f97316", yellow: "#eab308", green: "#22c55e", blue: "#3b82f6",
  purple: "#8b5cf6", pink: "#ec4899", white: "#f5f5f5", black: "#262626", gray: "#9ca3af", grey: "#9ca3af",
};

const findColor = (t: string) => Object.entries(COLORS).find(([w]) => t.includes(w))?.[1];

export function mockChat(prompt: string, scene: SceneSummary): { message: string; actions: SceneAction[] } {
  const t = prompt.toLowerCase();
  if (/\b(clear|reset|start over|empty)\b/.test(t)) return { message: "Cleared the scene.", actions: [{ type: "clear" }] };

  const target = scene.find((o) => t.includes(o.name.toLowerCase()) || (o.template && t.includes(o.template)));
  if (target && /\b(remove|delete)\b/.test(t)) return { message: `Removed ${target.name}.`, actions: [{ type: "remove", id: target.id }] };
  const color = findColor(t);
  if (target && color && /\b(make|paint|color|colour|turn)\b/.test(t))
    return { message: `Recolored ${target.name}.`, actions: [{ type: "set_color", id: target.id, color }] };

  const actions: SceneAction[] = [];
  for (const [re, template] of ROBOT_WORDS) if (re.test(t)) { actions.push({ type: "add_robot", template, color }); break; }
  for (const [re, key] of PROP_WORDS) {
    if (!re.test(t)) continue;
    const p = PROP_LIBRARY[key];
    actions.push({ type: "add_prop", name: p.name, geoms: p.geoms, color: p.color, fixed: p.fixed });
  }

  if (!actions.length)
    return {
      message: "(Offline mock — set LLM_API_KEY for real generation.) Try mentioning a robot (quadruped, arm, humanoid, hopper) or props (stairs, ramp, table, ball, crate, wall).",
      actions: [],
    };
  return { message: `(Offline mock) Added ${actions.length} item${actions.length > 1 ? "s" : ""} to the scene. Drag them around or keep chatting to refine.`, actions };
}

export function mockAsset(prompt: string): GeneratedAsset {
  const t = prompt.toLowerCase();
  const key = PROP_WORDS.find(([re]) => re.test(t))?.[1];
  if (key) {
    const p = PROP_LIBRARY[key];
    return { ...p, name: prompt.slice(0, 32) || p.name, color: findColor(t) ?? p.color };
  }
  const h = 0.3 + (prompt.length % 5) * 0.1;
  return {
    name: prompt.slice(0, 32) || "Custom asset",
    description: "Offline mock: stacked primitive tower",
    color: findColor(t) ?? "#14b8a6",
    fixed: false,
    geoms: [
      { shape: "box", size: [0.2, 0.2, h / 2], pos: [0, 0, h / 2] },
      { shape: "sphere", size: [0.12], pos: [0, 0, h + 0.12] },
    ],
  };
}
