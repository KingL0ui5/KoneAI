# Credits

| Name | Link | Licence | What we use it for |
| --- | --- | --- | --- |
| MuJoCo | https://github.com/google-deepmind/mujoco | Apache-2.0 | Physics for the packing station (live sim, validation) |
| MuJoCo Menagerie, `robotstudio_so101` | https://github.com/google-deepmind/mujoco_menagerie/tree/main/robotstudio_so101 | Apache-2.0 | Joint order, link lengths and STS3215 actuator parameters copied into `sim/kone_sim/scene.py` (no mesh files are shipped) |
| SO-ARM100 / SO-101 (The Robot Studio) | https://github.com/TheRobotStudio/SO-ARM100 | check before shipping hardware files | Reference arm design |
| three.js | https://github.com/mrdoob/three.js | MIT | Live viewport renderer |
| Astro, React, Tailwind CSS, Zod, Zustand | https://astro.build | MIT | Website framework |
| react-three-fiber, drei | https://github.com/pmndrs/react-three-fiber | MIT | Landing-page 3D animations |
| Geist fonts (Fontsource) | https://vercel.com/font | OFL-1.1 | Website typography |
| Claude (Anthropic API) | https://docs.anthropic.com | service | Reads the customer's description into a brief; chat edits; writes protocol searches, reads protocols and product specifications |
| ECB euro reference rates | https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml | public data | Currency conversion for the parts list |
| FastAPI, Uvicorn, httpx | https://fastapi.tiangolo.com | MIT / BSD-3 | Backend and sim server |
| Gymnasium, Stable-Baselines3, PyTorch | https://github.com/DLR-RM/stable-baselines3 | MIT / BSD | RL training template in `sim/` |
| MuJoCo Warp | https://github.com/google-deepmind/mujoco_warp | Apache-2.0 | GPU-parallel physics for practice runs (`sim/kone_sim/warp_env/`) |
| NVIDIA Warp | https://github.com/NVIDIA/warp | Apache-2.0 | GPU kernels and CUDA graphs under MuJoCo Warp |
| RSL-RL | https://github.com/leggedrobotics/rsl_rl | BSD-3-Clause | PPO for GPU practice runs (`sim/kone_sim/train_gpu.py`) |
| Keenable API | https://docs.keenable.ai | service | Supplier search, price and datasheet extraction for the BOM and motor check; protocol search, page reads and hardware specification search for the protocol flow |
| ANSI/SLAS microplate standards 1-2004 and 4-2004 | https://slas.org/SLAS/assets/File/public/standards/ANSI_SLAS_1-2004_FootprintDimensions.pdf | published standard | 96-well plate footprint and well positions used by the pipetting plan |
| Sigma-Aldrich qPCR Efficiency Determination Protocol | https://sigmaaldrich.com/US/en/technical-documents/protocol/genomics/qpcr/qpcr-efficiency-determination | cited, short quotes only | Source of the saved qPCR example in `contracts/protocol.example.json` |
| Opentrons labware definitions | https://github.com/Opentrons/opentrons/tree/edge/shared-data/labware/definitions | Apache-2.0 | Well, tube and tip sizes behind the miss tolerances in `sim/kone_sim/pipette_cell.py` (numbers only, no files copied) |
| PDF.js (pdfjs-dist 4.10.38, loaded from jsDelivr at run time) | https://github.com/mozilla/pdf.js | Apache-2.0 | Reads the text of a dropped paper in the browser (`apps/web/src/lib/paper.ts`) |
| Creem API | https://docs.creem.io | service | Checkout and payment webhook, for the Robot Pack, credits and the Protocol Pack |
| Verda Cloud API | https://docs.verda.com | service | GPU instances for practice runs (`integrations/verda.py`, endpoints as in the Apache-2.0 `verda` Python SDK) |
| TensorBoard | https://github.com/tensorflow/tensorboard | Apache-2.0 | Training curves shown in the Practice stage |
| Pillow | https://python-pillow.org | MIT-CMU | JPEG encoding of the policy playback stream |
| Labware dimension sources: en.wikipedia.org (Microplate), ariumlab.com, sibata.co.jp, harfington.com, haeberle-lab.de, scientificlabs.com, ecatalog.corning.com | page URLs in `services/api/kone_api/labware_defaults.py` | published product data | Standard labware sizes for the asset menu. Only published dimensions are used, each with its page URL; no files (CAD, meshes, images) are copied |

## Robot models and images

| Name | Link | Licence | Used for |
| --- | --- | --- | --- |
| MuJoCo Menagerie | https://github.com/google-deepmind/mujoco_menagerie | Per model: Apache-2.0 (robotstudio_so101, fanuc_crx5ia, flexiv_rizon4, flexiv_rizon4s, franka_emika_panda, franka_fr3, franka_fr3_v2, low_cost_robot_arm, rethink_robotics_sawyer, robotis_omy_3m, trs_so_arm100); MIT (agilex_piper, i2rt_yam, dynamixel_2r, seeed_rebot_devarm); BSD-3-Clause (arx_l5, kinova_gen3, kuka_iiwa_14, trossen_vx300s, trossen_wx250s, trossen_wxai, ufactory_lite6, ufactory_xarm7, unitree_z1, universal_robots_ur10e, universal_robots_ur5e) | The robot list in `apps/web/src/lib/robots.ts` (names, DoFs and licences from the README's Arms table) and the preview images in `apps/web/public/robots/`, copied from the repository's `assets/` folder |
