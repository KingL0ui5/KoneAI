/** Test scenarios shown on the testing dashboard: those implied by the prompt plus cases the user queues for the next training round. */
import { words, type Brief } from "@/lib/api";

export type Scenario = { id: string; text: string; origin: "prompt" | "suggested" | "user"; status: "covered" | "queued" };

const names = (brief: Brief) => brief.items.filter((i) => i.accepted).map((i) => words(i.item_id));

/** The user-specific scenarios implied by the initial prompt; these are what the standard test suite exercises. */
export function scenariosFromBrief(brief: Brief): Scenario[] {
  const texts = names(brief).map((n) => `Move every ${n} to the container`);
  if (texts.length >= 2) texts.push("All items in one run, in any order");
  return texts.map((text, i) => ({ id: `prompt_${i}`, text, origin: "prompt", status: "covered" }));
}

/**
 * PLACEHOLDER for the LLM integration: returns three deterministic test-case sentences built from the brief.
 * Replace the body with a call to the backend LLM route; same return shape.
 */
export async function draftTestCases(brief: Brief, hint: string): Promise<string[]> {
  await new Promise((r) => setTimeout(r, 500));
  const n = names(brief);
  const [a, b, c] = [n[0] ?? "item", n[1] ?? n[0] ?? "item", n[2] ?? n[0] ?? "item"];
  const h = hint.trim().replace(/[.\s]+$/, "");
  return [
    h ? `${h}, while a ${a} is knocked over before the robot reaches it` : `A ${a} is knocked over before the robot reaches it`,
    `Two ${b}s are swapped mid-run`,
    `The container is moved 5 cm while the robot is carrying a ${c}`,
  ];
}

const store = () => (typeof localStorage === "undefined" ? null : localStorage);

export function loadCases(sceneId: string): Scenario[] {
  try {
    const v: unknown = JSON.parse(store()?.getItem(`kone_cases_${sceneId}`) ?? "[]");
    return Array.isArray(v) ? (v as Scenario[]) : [];
  } catch {
    return [];
  }
}

export function saveCases(sceneId: string, cases: Scenario[]): void {
  try {
    store()?.setItem(`kone_cases_${sceneId}`, JSON.stringify(cases));
  } catch {
    /* storage full or blocked: the cases stay in memory for this visit */
  }
}

/** The training round this scene is on (starts at 1); `bump` moves it to the next round. */
export function iteration(sceneId: string, bump = false): number {
  const key = `kone_iter_${sceneId}`;
  try {
    const n = Math.max(1, Number(store()?.getItem(key)) || 1) + (bump ? 1 : 0);
    if (bump) store()?.setItem(key, String(n));
    return n;
  } catch {
    return 1;
  }
}
