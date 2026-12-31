"""Bounded identifier checks shared by fixture, policy, and tool validation."""

import re
from typing import TypeGuard

RESOURCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._#-]{0,63}$")
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
STEP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
VARIABLE_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def is_valid_resource_id(value: object) -> TypeGuard[str]:
    return (
        isinstance(value, str) and bool(RESOURCE_ID_PATTERN.fullmatch(value)) and ".." not in value
    )


def is_valid_correlation_id(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(CORRELATION_ID_PATTERN.fullmatch(value))


def is_valid_name(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(NAME_PATTERN.fullmatch(value))


def is_valid_step_id(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(STEP_ID_PATTERN.fullmatch(value))


def is_valid_variable_name(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(VARIABLE_NAME_PATTERN.fullmatch(value))
