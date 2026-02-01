import os
import time
from typing import Dict, Optional

import requests

_token_cache: Dict[str, str] = {}
_token_exp: Dict[str, float] = {}

def get_m2m_token() -> str:
    key = "default"
    now = time.time()
    if key in _token_cache and now < _token_exp.get(key, 0) - 30:
        return _token_cache[key]

    domain = os.environ["AUTH0_DOMAIN"].rstrip("/")
    url = f"https://{domain}/oauth/token"
    payload = {
        "grant_type": "client_credentials",
        "client_id": os.environ["AUTH0_CLIENT_ID"],
        "client_secret": os.environ["AUTH0_CLIENT_SECRET"],
        "audience": os.environ["AUTH0_AUDIENCE"],
    }
    r = requests.post(url, json=payload, timeout=10)
    r.raise_for_status()
    data = r.json()
    token = data["access_token"]
    expires_in = int(data.get("expires_in", 3600))
    _token_cache[key] = token
    _token_exp[key] = now + expires_in
    return token
