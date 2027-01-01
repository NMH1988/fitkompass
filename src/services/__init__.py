"""The service layer (T12.3): what a page orchestrates today, called by the API's routers.

A service takes plain values (later the acting user's keyed ID) and calls the store, the agents and
the tools in the right order; it never adds an authorisation check in place of the store's. Each
domain ticket of Epic 12 moves its page's orchestration from `views/` into a module here, which the
page and the router both call until the page moves.
"""
