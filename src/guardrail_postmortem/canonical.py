"""Strict canonical JSON and stable content digests."""

import hashlib
import json
import re

from .errors import CanonicalJSONError

PREFIX_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


def _validate_json_value(value: object, path: str) -> None:
    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        raise CanonicalJSONError(f"Floating-point values are not allowed at {path}.")
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json_value(item, f"{path}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalJSONError(f"Object keys must be strings at {path}.")
            _validate_json_value(item, f"{path}.{key}")
        return
    raise CanonicalJSONError(f"Unsupported value type {type(value).__name__} at {path}.")


def canonical_json(value: object) -> bytes:
    """Encode a restricted JSON value with sorted keys and compact separators."""
    _validate_json_value(value, "$")
    try:
        text = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        return text.encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalJSONError(f"Value cannot be encoded as canonical JSON: {exc}") from exc


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_digest(value: object) -> str:
    return sha256_hex(canonical_json(value))


def domain_digest(domain: str, value: object) -> str:
    if not isinstance(domain, str) or not domain:
        raise ValueError("Domain separator must be a non-empty string.")
    payload = domain.encode("utf-8") + b"\x00" + canonical_json(value)
    return sha256_hex(payload)


def stable_id(prefix: str, domain: str, value: object) -> str:
    if not PREFIX_PATTERN.fullmatch(prefix):
        raise ValueError("Identifier prefix must be lowercase letters, digits, or hyphens.")
    return f"{prefix}-{domain_digest(domain, value)}"
