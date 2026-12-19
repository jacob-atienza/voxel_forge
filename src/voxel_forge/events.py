"""Structured operational events with an explicit, non-secret field contract."""

import json
import logging

logger = logging.getLogger("voxel_forge")


def event(name: str, **fields: str | int | float | bool) -> None:
    logger.info(json.dumps({"event": name, **fields}, allow_nan=False))
