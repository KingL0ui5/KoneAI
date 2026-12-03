"""Web-sourced facts shown to the customer: the priced parts list, the motor check and labware sizes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from kone_api import bom, labware
from kone_api.routes.simulations import get_scene

router = APIRouter(prefix="/api")


@router.get("/bom")
async def get_bom(scene_id: str, refresh: bool = False):
    return await bom.build_bom(get_scene(scene_id), refresh)


@router.get("/spec/servo")
async def get_servo_spec(refresh: bool = False):
    return await bom.servo_spec(refresh)


@router.get("/labware/search")
async def search_labware(q: str = "", refresh: bool = False):
    if not q.strip():
        raise HTTPException(422, "q must not be empty")
    return await labware.search(q, refresh)


@router.get("/labware/catalog")
def labware_catalog():
    return labware.catalog()
