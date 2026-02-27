"""Apply strategist overrides to config without mutating original."""

import copy
import json
import logging

from redis_layer.keys import strategist_overrides
from redis_layer.operations import RedisOperations
from .schema import GlobalConfig

logger = logging.getLogger(__name__)


def apply_overrides(config: GlobalConfig, redis_ops: RedisOperations) -> GlobalConfig:
    """Read strategist:overrides from Redis and return a new config with overrides applied.

    Does NOT mutate the original config.
    Returns the original config unchanged if no overrides or on error.
    """
    try:
        raw = redis_ops.string_get(strategist_overrides())
        if not raw:
            return config
        overrides = json.loads(raw)
        if not overrides:
            return config
    except Exception:
        return config

    new_config = copy.deepcopy(config)

    for path, value in overrides.items():
        try:
            parts = path.split(".")
            if len(parts) != 2:
                continue
            section_name, field_name = parts
            section = getattr(new_config, section_name, None)
            if section is None:
                continue
            if not hasattr(section, field_name):
                continue

            # Cast to the correct type
            current_val = getattr(section, field_name)
            if isinstance(current_val, float):
                setattr(section, field_name, float(value))
            elif isinstance(current_val, int):
                setattr(section, field_name, int(float(value)))
            elif isinstance(current_val, bool):
                setattr(section, field_name, str(value).lower() in ("true", "1"))
            else:
                setattr(section, field_name, value)

        except Exception as e:
            logger.warning("Override failed for %s: %s", path, e)

    return new_config
