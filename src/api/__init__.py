"""The JSON API (T12.3, D33, D35): the HTTP layer the web app talks to, beside the Streamlit pages.

`app.create_app()` builds it; `python -m src.api` serves it with uvicorn on this machine. Routers
(`routers/`) do HTTP only: they parse with the request models (`schemas/`), call one function of
`src/services/` and map its answer. The store keeps the authorisation, as it does for the pages.
"""
