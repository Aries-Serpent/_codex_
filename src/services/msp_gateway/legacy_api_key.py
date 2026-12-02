"""Compatibility-only lookup for legacy MSP Gateway API-key records."""

from hashlib import sha256

_MAX_LEGACY_API_KEY_BYTES = 512


def legacy_hash_api_key(api_key: str) -> str:
    """Reproduce the legacy identifier only for immediate PBKDF2 migration."""
    try:
        candidate_bytes = api_key.encode("utf-8")
    except (AttributeError, UnicodeEncodeError) as exc:
        raise ValueError("Legacy API key material is invalid") from exc
    if len(candidate_bytes) > _MAX_LEGACY_API_KEY_BYTES:
        raise ValueError("Legacy API key material exceeds the maximum allowed length")
    return sha256(  # nosec B324
        candidate_bytes,  # lgtm[py/weak-sensitive-data-hashing]
        usedforsecurity=False,
    ).hexdigest()
