import type { Body, RobotTemplate, Vec3 } from "./types";

const ACCENT = "#e5e7eb";

const hinge = (axis: Vec3, range: [number, number]) => ({ type: "hinge" as const, axis, range });

function quadruped(): Body {
  const leg = (name: string, x: number, y: number): Body => ({
    name: `${name}_hip`,
    pos: [x, y, 0],
    joint: hinge([0, 1, 0], [-45, 45]),
    geoms: [{ shape: "capsule", size: [0.03, 0.1], pos: [0, 0, -0.1] }],
    children: [
      {
        name: `${name}_knee`,
        pos: [0, 0, -0.2],
        joint: hinge([0, 1, 0], [-90, 10]),
        geoms: [
          { shape: "capsule", size: [0.025, 0.1], pos: [0, 0, -0.1] },
          { shape: "sphere", size: [0.03], pos: [0, 0, -0.2], color: ACCENT },
        ],
      },
    ],
  });
  return {
    name: "torso",
    pos: [0, 0, 0.45],
    geoms: [
      { shape: "box", size: [0.3, 0.15, 0.06] },
      { shape: "sphere", size: [0.07], pos: [0.33, 0, 0.04], color: ACCENT },
    ],
    children: [leg("fl", 0.25, 0.15), leg("fr", 0.25, -0.15), leg("bl", -0.25, 0.15), leg("br", -0.25, -0.15)],
  };
}

function arm(): Body {
  return {
    name: "base",
    pos: [0, 0, 0.05],
    geoms: [{ shape: "cylinder", size: [0.12, 0.05], color: ACCENT }],
    children: [
      {
        name: "shoulder_yaw",
        pos: [0, 0, 0.05],
        joint: hinge([0, 0, 1], [-180, 180]),
        geoms: [{ shape: "cylinder", size: [0.07, 0.05], pos: [0, 0, 0.05] }],
        children: [
          {
            name: "shoulder_pitch",
            pos: [0, 0, 0.1],
            joint: hinge([0, 1, 0], [-90, 90]),
            geoms: [{ shape: "capsule", size: [0.045, 0.2], pos: [0, 0, 0.2] }],
            children: [
              {
                name: "elbow",
                pos: [0, 0, 0.4],
                joint: hinge([0, 1, 0], [-135, 135]),
                geoms: [{ shape: "capsule", size: [0.035, 0.15], pos: [0, 0, 0.15] }],
                children: [
                  {
                    name: "wrist",
                    pos: [0, 0, 0.3],
                    joint: hinge([0, 0, 1], [-180, 180]),
                    geoms: [
                      { shape: "box", size: [0.06, 0.03, 0.015], pos: [0, 0, 0.015], color: ACCENT },
                      { shape: "box", size: [0.01, 0.02, 0.04], pos: [0.045, 0, 0.07], color: ACCENT },
                      { shape: "box", size: [0.01, 0.02, 0.04], pos: [-0.045, 0, 0.07], color: ACCENT },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    ],
  };
}

function humanoid(): Body {
  const limb = (name: string, pos: Vec3, upper: number, lower: number, r: number, foot: boolean): Body => ({
    name: `${name}_upper`,
    pos,
    joint: hinge([0, 1, 0], [-90, 90]),
    geoms: [{ shape: "capsule", size: [r, upper / 2], pos: [0, 0, -upper / 2] }],
    children: [
      {
        name: `${name}_lower`,
        pos: [0, 0, -upper],
        joint: hinge([0, 1, 0], foot ? [-150, 0] : [0, 150]),
        geoms: [
          { shape: "capsule", size: [r * 0.85, lower / 2], pos: [0, 0, -lower / 2] },
          foot
            ? { shape: "box", size: [0.1, 0.05, 0.025], pos: [0.05, 0, -lower - 0.035], color: ACCENT }
            : { shape: "sphere", size: [0.04], pos: [0, 0, -lower - 0.03], color: ACCENT },
        ],
      },
    ],
  });
  return {
    name: "pelvis",
    pos: [0, 0, 0.98],
    geoms: [{ shape: "box", size: [0.09, 0.14, 0.06] }],
    children: [
      {
        name: "torso",
        pos: [0, 0, 0.06],
        joint: hinge([0, 1, 0], [-30, 60]),
        geoms: [
          { shape: "box", size: [0.1, 0.16, 0.2], pos: [0, 0, 0.2] },
          { shape: "sphere", size: [0.1], pos: [0, 0, 0.55], color: ACCENT },
        ],
        children: [limb("l_arm", [0, 0.21, 0.36], 0.26, 0.24, 0.04, false), limb("r_arm", [0, -0.21, 0.36], 0.26, 0.24, 0.04, false)],
      },
      limb("l_leg", [0, 0.08, -0.04], 0.42, 0.42, 0.055, true),
      limb("r_leg", [0, -0.08, -0.04], 0.42, 0.42, 0.055, true),
    ],
  };
}

function hopper(): Body {
  return {
    name: "torso",
    pos: [0, 0, 1.02],
    geoms: [{ shape: "capsule", size: [0.05, 0.2], pos: [0, 0, 0.2] }],
    children: [
      {
        name: "thigh",
        joint: hinge([0, 1, 0], [-150, 0]),
        geoms: [{ shape: "capsule", size: [0.05, 0.225], pos: [0, 0, -0.225] }],
        children: [
          {
            name: "leg",
            pos: [0, 0, -0.45],
            joint: hinge([0, 1, 0], [-150, 0]),
            geoms: [{ shape: "capsule", size: [0.04, 0.25], pos: [0, 0, -0.25] }],
            children: [
              {
                name: "foot",
                pos: [0, 0, -0.5],
                joint: hinge([0, 1, 0], [-45, 45]),
                geoms: [{ shape: "capsule", size: [0.06, 0.13], pos: [0.06, 0, 0], euler: [0, 90, 0], color: ACCENT }],
              },
            ],
          },
        ],
      },
    ],
  };
}

export const ROBOT_TEMPLATES: Record<RobotTemplate, { label: string; description: string; build: () => Body }> = {
  quadruped: { label: "Quadruped", description: "Four-legged walker, 8 hinge joints", build: quadruped },
  arm: { label: "Robot Arm", description: "4-DoF manipulator with gripper, fixed base", build: arm },
  humanoid: { label: "Humanoid", description: "Simplified biped, 9 hinge joints", build: humanoid },
  hopper: { label: "Hopper", description: "Single-legged planar hopper", build: hopper },
};

export function countJoints(body: Body): number {
  return (body.joint ? 1 : 0) + (body.children ?? []).reduce((n, c) => n + countJoints(c), 0);
}
