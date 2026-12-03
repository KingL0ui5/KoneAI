# Credits

| Name | Link | Licence | What we use it for |
| --- | --- | --- | --- |
| MuJoCo | https://github.com/google-deepmind/mujoco | Apache-2.0 | Physics for the packing station (live sim, validation) |
| MuJoCo Menagerie, `robotstudio_so101` | https://github.com/google-deepmind/mujoco_menagerie/tree/main/robotstudio_so101 | Apache-2.0 | Joint order, link lengths and STS3215 actuator parameters copied into `sim/kone_sim/scene.py` (no mesh files are shipped) |
| MuJoCo Menagerie, `stanford_tidybot` | https://github.com/google-deepmind/mujoco_menagerie/tree/main/stanford_tidybot | MIT | TidyBot mobile picker; loaded unmodified from a local Menagerie checkout (no files are shipped in this repo) |
| MuJoCo Menagerie, `boston_dynamics_spot` | https://github.com/google-deepmind/mujoco_menagerie/tree/main/boston_dynamics_spot | BSD-3-Clause | Spot with arm, view-only robot; loaded from the Menagerie checkout |
| MuJoCo Menagerie, `pal_talos` | https://github.com/google-deepmind/mujoco_menagerie/tree/main/pal_talos | Apache-2.0 | TALOS, view-only robot; loaded from the Menagerie checkout |
| MuJoCo Menagerie, `unitree_g1` | https://github.com/google-deepmind/mujoco_menagerie/tree/main/unitree_g1 | BSD-3-Clause | G1 with hands, view-only robot; loaded from the Menagerie checkout |
| SO-ARM100 / SO-101 (The Robot Studio) | https://github.com/TheRobotStudio/SO-ARM100 | check before shipping hardware files | Reference arm design |
| three.js | https://github.com/mrdoob/three.js | MIT | Live viewport renderer |
| Astro, React, Tailwind CSS, Zod, Zustand | https://astro.build | MIT | Website framework |
| react-three-fiber, drei | https://github.com/pmndrs/react-three-fiber | MIT | Landing-page 3D animations |
| Geist fonts (Fontsource) | https://vercel.com/font | OFL-1.1 | Website typography |
| Claude (Anthropic API) | https://docs.anthropic.com | service | Reads the customer's description into a brief; chat edits |
| ECB euro reference rates | https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml | public data | Currency conversion for the parts list |
| FastAPI, Uvicorn, httpx | https://fastapi.tiangolo.com | MIT / BSD-3 | Backend and sim server |
| Gymnasium, Stable-Baselines3, PyTorch | https://github.com/DLR-RM/stable-baselines3 | MIT / BSD | RL training template in `sim/` |
| Keenable API | https://docs.keenable.ai | service | Supplier search, price and datasheet extraction for the BOM and motor check |
| Creem API | https://docs.creem.io | service | Checkout and payment webhook |

## Robot models and images

| Name | Link | Licence | Used for |
| --- | --- | --- | --- |
| MuJoCo Menagerie | https://github.com/google-deepmind/mujoco_menagerie | Per model: Apache-2.0 (robotstudio_so101, fanuc_crx5ia, flexiv_rizon4, flexiv_rizon4s, franka_emika_panda, franka_fr3, franka_fr3_v2, low_cost_robot_arm, rethink_robotics_sawyer, robotis_omy_3m, trs_so_arm100); MIT (agilex_piper, i2rt_yam, dynamixel_2r, seeed_rebot_devarm); BSD-3-Clause (arx_l5, kinova_gen3, kuka_iiwa_14, trossen_vx300s, trossen_wx250s, trossen_wxai, ufactory_lite6, ufactory_xarm7, unitree_z1, universal_robots_ur10e, universal_robots_ur5e) | The robot list in `apps/web/src/lib/robots.ts` (names, DoFs and licences from the README's Arms table) and the preview images in `apps/web/public/robots/`, copied from the repository's `assets/` folder |
