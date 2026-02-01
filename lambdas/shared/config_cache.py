import json
import os
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

import boto3

_ssm = boto3.client("ssm")

@dataclass
class CachedValue:
    value: Any
    loaded_at: float

_cache: Dict[str, CachedValue] = {}

def get_ssm_json(name: str, ttl_seconds: int = 300) -> Any:
    now = time.time()
    cached = _cache.get(name)
    if cached and (now - cached.loaded_at) < ttl_seconds:
        return cached.value

    resp = _ssm.get_parameter(Name=name, WithDecryption=True)
    raw = resp["Parameter"]["Value"]
    val = json.loads(raw)
    _cache[name] = CachedValue(value=val, loaded_at=now)
    return val
