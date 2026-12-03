"""Web-sourced facts shown to the customer: the priced parts list and the motor check."""

from __future__ import annotations

from fastapi import APIRouter

from kone_api import bom
from kone_api.routes.simulations import get_scene

router = APIRouter(prefix="/api")


@router.get("/bom")
async def get_bom(scene_id: str, refresh: bool = False):
    return await bom.build_bom(get_scene(scene_id), refresh)


@router.get("/spec/servo")
async def get_servo_spec(refresh: bool = False):
    return await bom.servo_spec(refresh)
