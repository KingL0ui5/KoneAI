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
| Claude (Anthropic API) | https://docs.anthropic.com | service | Reads the customer's description into a brief; chat edits |
| ECB euro reference rates | https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml | public data | Currency conversion for the parts list |
| FastAPI, Uvicorn, httpx | https://fastapi.tiangolo.com | MIT / BSD-3 | Backend and sim server |
| Gymnasium, Stable-Baselines3, PyTorch | https://github.com/DLR-RM/stable-baselines3 | MIT / BSD | RL training template in `sim/` |
| Keenable API | https://docs.keenable.ai | service | Supplier search, price and datasheet extraction for the BOM and motor check; labware search (web search and page reads for published dimensions) |
| Labware dimension sources: en.wikipedia.org (Microplate), ariumlab.com, sibata.co.jp, harfington.com, haeberle-lab.de, scientificlabs.com, ecatalog.corning.com | page URLs in `services/api/kone_api/labware_defaults.py` | published product data | Standard labware sizes for the asset menu. Only published dimensions are used, each with its page URL; no files (CAD, meshes, images) are copied |
| Creem API | https://docs.creem.io | service | Checkout and payment webhook |
