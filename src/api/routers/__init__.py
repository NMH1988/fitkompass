"""The API's routers (T12.3): one module per domain, HTTP only.

A router parses with `src.api.schemas`, takes what the server knows from `src.api.deps`, calls one
function of `src/services/` and maps its answer; it imports no store, agent, tool or retrieval
module (`tests/test_api_layout.py`). Every operation has a fixed `operation_id`, so renaming a
Python function never renames the web app's generated client.
"""
