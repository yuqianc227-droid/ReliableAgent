"""Shared strict JSON decoding for model-generated objects."""

import json
import math


class DuplicateKey(ValueError):
    pass


class NonstandardConstant(ValueError):
    pass


class NonfiniteNumber(ValueError):
    pass


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise DuplicateKey
        obj[key] = value
    return obj


def _reject_constant(_):
    raise NonstandardConstant


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise NonfiniteNumber
    return value


def strict_json_loads(text):
    return json.loads(text, object_pairs_hook=_unique_object,
                      parse_constant=_reject_constant, parse_float=_finite_float)
