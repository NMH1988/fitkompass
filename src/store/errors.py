"""The store's own error, in a module of its own so the cipher and the connection share it."""


class StoreError(RuntimeError):
    """Raised when the store file cannot be used, e.g. it has a newer schema than this code."""
