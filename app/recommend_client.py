import os
import requests
from .messages import RECOMMENDATION_ERROR

RECOMMENDATION_URL = os.getenv("RECOMMENDATION_URL", "http://localhost:8080/recommendation")

def get_recommendation(payload, timeout=10):
    # try:
    #     resp = requests.post(RECOMMENDATION_URL, json=payload, timeout=timeout)
    #     resp.raise_for_status()
    #     data = resp.json()
    #     # ожидаем {"фундамент": "Плитный"} или {"foundation":"..."}
    #     foundation = data.get("фундамент") or data.get("foundation") or data.get("foundation_type")
    #     return True, foundation
    # except Exception as e:
    #     return False, str(e)
    return True, {"foundation": "Плитный"}
