import hashlib


def advisory_lock_id(scope: str) -> int:
    digest = hashlib.sha256(scope.encode()).digest()
    return int.from_bytes(digest[:8], signed=True)
