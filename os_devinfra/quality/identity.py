"""Deterministic identity primitives for development quality contracts."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

DIGEST_ALGORITHM = "sha256"
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


class ContractError(ValueError):
    """A quality contract is malformed or unsupported."""


def parse_contract_json(raw: str) -> Any:
    """Duplicate keys cannot choose between two schema or executable identities."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ContractError(f"duplicate JSON contract key: {key}")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique)


def _json_value(value: Any, *, path: str = "$") -> Any:
    """Return a closed JSON value, rejecting ambiguous Python encodings."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        raise ContractError(f"{path}: floating-point values are not canonical")
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractError(f"{path}: object keys must be strings")
            result[key] = _json_value(item, path=f"{path}.{key}")
        return result
    if isinstance(value, (list, tuple)):
        return [_json_value(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    raise ContractError(f"{path}: unsupported canonical value {type(value).__name__}")


def canonical_json(value: Any) -> bytes:
    """Serialize a closed JSON value without platform- or locale-dependent form."""
    return json.dumps(
        _json_value(value),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def digest_payload(domain: str, value: Any) -> str:
    """Hash canonical JSON with a domain separator to prevent cross-type reuse."""
    if not domain or any(character.isspace() for character in domain):
        raise ContractError("digest domain must be a non-empty token")
    material = b"gepetto-quality\0" + domain.encode("ascii") + b"\0" + canonical_json(value)
    return f"{DIGEST_ALGORITHM}:{hashlib.sha256(material).hexdigest()}"


def digest_content(content: bytes) -> str:
    """Hash exact file bytes; LF and CRLF deliberately produce different identities."""
    if not isinstance(content, bytes):
        raise ContractError("content must be bytes; text normalization is forbidden")
    return f"{DIGEST_ALGORITHM}:{hashlib.sha256(content).hexdigest()}"


def validate_digest(value: str, *, field: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ContractError(f"{field} must be a sha256:<lowercase-hex> digest")
    return value


def strict_object(
    value: Any,
    *,
    required: Sequence[str],
    contract: str,
) -> Mapping[str, Any]:
    """Validate an exact object shape; v1 contracts have no extension bag."""
    if not isinstance(value, Mapping):
        raise ContractError(f"{contract} must be an object")
    required_set = set(required)
    actual = set(value)
    missing = sorted(required_set - actual)
    unknown = sorted(actual - required_set)
    if missing or unknown:
        details = []
        if missing:
            details.append(f"missing={missing}")
        if unknown:
            details.append(f"unknown={unknown}")
        raise ContractError(f"{contract} has invalid fields ({', '.join(details)})")
    return value


def require_text(value: Any, *, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value):
        qualifier = "a string" if allow_empty else "a non-empty string"
        raise ContractError(f"{field} must be {qualifier}")
    return value


def require_schema(value: Any, *, contract: str) -> int:
    if type(value) is not int or value != 1:
        raise ContractError(f"unsupported {contract} schema_version {value!r}; supported=[1]")
    return value
