/** The four steps of the studio, in order. `path` is appended to /studio/<id>. */
export type Stage = "environment" | "practice" | "live" | "pack";

export const STAGES: { id: Stage; label: string; path: string }[] = [
  { id: "environment", label: "Environment", path: "" },
  { id: "practice", label: "Practice", path: "/train" },
  { id: "live", label: "Live", path: "/live" },
  { id: "pack", label: "Robot Pack", path: "/pack" },
];
