/** The four steps of the studio, in order. `path` is appended to /studio/<id>. */
export type Stage = "environment" | "practice" | "live" | "pack";

export const STAGES: { id: Stage; label: string; path: string }[] = [
  { id: "environment", label: "Environment", path: "" },
  { id: "practice", label: "Training", path: "/train" },
  { id: "live", label: "Inference", path: "/live" },
  { id: "pack", label: "Summary", path: "/pack" },
];
