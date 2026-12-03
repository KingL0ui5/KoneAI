/** Robot arms that have a MuJoCo model in MuJoCo Menagerie. The picker in the Environment screen lists these. */
export type Robot = {
  /** Menagerie directory name, e.g. "franka_emika_panda". */
  id: string;
  name: string;
  maker: string;
  /** Degrees of freedom of the Menagerie model, as listed in its README (includes gripper joints where modelled). */
  dof: number;
  description: string;
  /** Path under /public, e.g. "/robots/franka_emika_panda.png". The preview image from the Menagerie README. */
  image: string;
  menagerie_url: string;
  /** Licence of that model in Menagerie. */
  license: string;
  /** True for the built-in default arm. Which arms the simulation can run right now comes from `GET /api/robots`. */
  in_sim: boolean;
};

/** Every model in the "Arms" table of the Menagerie README. Ids, DoFs and licences are taken from that table. */
export const ROBOTS: Robot[] = [
  { id: "robotstudio_so101", name: "SO-101", maker: "The Robot Studio", dof: 6, description: "Low-cost 3D-printed 5-axis arm with a gripper. The class of arm the simulation runs today.", image: "/robots/robotstudio_so101.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/robotstudio_so101", license: "Apache-2.0", in_sim: true },
  { id: "agilex_piper", name: "PiPER", maker: "AgileX Robotics", dof: 8, description: "Lightweight 6-axis arm with a gripper.", image: "/robots/agilex_piper.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/agilex_piper", license: "MIT", in_sim: false },
  { id: "arx_l5", name: "L5", maker: "ARX", dof: 8, description: "Lightweight 6-axis arm with a gripper.", image: "/robots/arx_l5.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/arx_l5", license: "BSD-3-Clause", in_sim: false },
  { id: "fanuc_crx5ia", name: "CRX-5iA", maker: "FANUC", dof: 6, description: "6-axis collaborative industrial arm.", image: "/robots/fanuc_crx5ia.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/fanuc_crx5ia", license: "Apache-2.0", in_sim: false },
  { id: "flexiv_rizon4", name: "Rizon 4", maker: "Flexiv Robotics", dof: 7, description: "7-axis force-controlled collaborative arm.", image: "/robots/flexiv_rizon4.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/flexiv_rizon4", license: "Apache-2.0", in_sim: false },
  { id: "flexiv_rizon4s", name: "Rizon 4s", maker: "Flexiv Robotics", dof: 7, description: "7-axis collaborative arm, a variant of the Rizon 4.", image: "/robots/flexiv_rizon4s.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/flexiv_rizon4s", license: "Apache-2.0", in_sim: false },
  { id: "franka_emika_panda", name: "Panda", maker: "Franka Emika", dof: 9, description: "7-axis research arm with a two-finger gripper.", image: "/robots/franka_emika_panda.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/franka_emika_panda", license: "Apache-2.0", in_sim: false },
  { id: "franka_fr3", name: "FR3", maker: "Franka Robotics", dof: 7, description: "7-axis research arm, the successor to the Panda.", image: "/robots/franka_fr3.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/franka_fr3", license: "Apache-2.0", in_sim: false },
  { id: "franka_fr3_v2", name: "FR3 v2", maker: "Franka Robotics", dof: 7, description: "7-axis research arm, second version of the FR3 model.", image: "/robots/franka_fr3_v2.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/franka_fr3_v2", license: "Apache-2.0", in_sim: false },
  { id: "i2rt_yam", name: "YAM", maker: "I2RT Robotics", dof: 8, description: "Lightweight 6-axis arm with a gripper.", image: "/robots/i2rt_yam.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/i2rt_yam", license: "MIT", in_sim: false },
  { id: "kinova_gen3", name: "Gen3", maker: "Kinova Robotics", dof: 7, description: "7-axis lightweight research arm.", image: "/robots/kinova_gen3.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/kinova_gen3", license: "BSD-3-Clause", in_sim: false },
  { id: "kuka_iiwa_14", name: "LBR iiwa 14", maker: "KUKA", dof: 7, description: "7-axis lightweight collaborative arm.", image: "/robots/kuka_iiwa_14.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/kuka_iiwa_14", license: "BSD-3-Clause", in_sim: false },
  { id: "low_cost_robot_arm", name: "Low-Cost Robot Arm", maker: "Open-source design", dof: 6, description: "Low-cost open-source arm with a gripper.", image: "/robots/low_cost_robot_arm.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/low_cost_robot_arm", license: "Apache-2.0", in_sim: false },
  { id: "rethink_robotics_sawyer", name: "Sawyer", maker: "Rethink Robotics", dof: 7, description: "7-axis single-arm collaborative robot.", image: "/robots/rethink_robotics_sawyer.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/rethink_robotics_sawyer", license: "Apache-2.0", in_sim: false },
  { id: "dynamixel_2r", name: "Dynamixel 2R", maker: "ROBOTIS", dof: 2, description: "Two-joint planar arm built from Dynamixel servos.", image: "/robots/dynamixel_2r.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/dynamixel_2r", license: "MIT", in_sim: false },
  { id: "robotis_omy_3m", name: "OMY-3M", maker: "ROBOTIS", dof: 6, description: "6-axis arm.", image: "/robots/robotis_omy_3m.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/robotis_omy_3m", license: "Apache-2.0", in_sim: false },
  { id: "seeed_rebot_devarm", name: "reBot DevArm", maker: "Seeed Studio", dof: 8, description: "Desktop development arm with a gripper.", image: "/robots/seeed_rebot_devarm.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/seeed_rebot_devarm", license: "MIT", in_sim: false },
  { id: "trs_so_arm100", name: "SO-ARM100", maker: "The Robot Studio", dof: 6, description: "Low-cost 3D-printed 5-axis arm with a gripper.", image: "/robots/trs_so_arm100.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/trs_so_arm100", license: "Apache-2.0", in_sim: false },
  { id: "trossen_vx300s", name: "ViperX 300 S", maker: "Trossen Robotics", dof: 8, description: "6-axis research arm with a parallel gripper.", image: "/robots/trossen_vx300s.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/trossen_vx300s", license: "BSD-3-Clause", in_sim: false },
  { id: "trossen_wx250s", name: "WidowX 250 S", maker: "Trossen Robotics", dof: 8, description: "Compact 6-axis research arm with a parallel gripper.", image: "/robots/trossen_wx250s.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/trossen_wx250s", license: "BSD-3-Clause", in_sim: false },
  { id: "trossen_wxai", name: "WidowX AI", maker: "Trossen Robotics", dof: 8, description: "6-axis research arm with a gripper.", image: "/robots/trossen_wxai.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/trossen_wxai", license: "BSD-3-Clause", in_sim: false },
  { id: "ufactory_lite6", name: "Lite 6", maker: "UFACTORY", dof: 6, description: "Compact 6-axis desktop arm.", image: "/robots/ufactory_lite6.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/ufactory_lite6", license: "BSD-3-Clause", in_sim: false },
  { id: "ufactory_xarm7", name: "xArm 7", maker: "UFACTORY", dof: 13, description: "7-axis arm with a gripper.", image: "/robots/ufactory_xarm7.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/ufactory_xarm7", license: "BSD-3-Clause", in_sim: false },
  { id: "unitree_z1", name: "Z1", maker: "Unitree Robotics", dof: 6, description: "Lightweight 6-axis arm.", image: "/robots/unitree_z1.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/unitree_z1", license: "BSD-3-Clause", in_sim: false },
  { id: "universal_robots_ur10e", name: "UR10e", maker: "Universal Robots", dof: 6, description: "6-axis collaborative arm with a long reach.", image: "/robots/universal_robots_ur10e.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/universal_robots_ur10e", license: "BSD-3-Clause", in_sim: false },
  { id: "universal_robots_ur5e", name: "UR5e", maker: "Universal Robots", dof: 6, description: "6-axis collaborative arm.", image: "/robots/universal_robots_ur5e.png", menagerie_url: "https://github.com/google-deepmind/mujoco_menagerie/tree/main/universal_robots_ur5e", license: "BSD-3-Clause", in_sim: false },
];

export const DEFAULT_ROBOT_ID = "robotstudio_so101";
