"""Helpers shared by the API tests."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

# The app only answers requests addressed to 127.0.0.1 / localhost (see
# freemywallet/security.py), like the browser sends them.
LOCAL_URL = "http://127.0.0.1:8000"


def local_client(app: FastAPI, **kwargs: Any) -> TestClient:
    return TestClient(app, base_url=LOCAL_URL, **kwargs)
