"""One request in, one response out. These helpers make no provider call."""
import json
import math
import sys


def read_case(stream=None):
    stream = sys.stdin if stream is None else stream
    text = stream.read(1024 * 1024 + 1)
    if len(text.encode("utf-8")) > 1024 * 1024:
        raise ValueError("adapter input is too large")
    def invalid_constant(_value):
        raise ValueError("invalid JSON number")
    try:
        value = json.loads(text, parse_constant=invalid_constant)
    except (ValueError, TypeError):
        raise ValueError("adapter input must be one JSON object") from None
    if not isinstance(value, dict):
        raise ValueError("adapter input must be one JSON object")
    return value


def result(output, usage=None):
    text = output if isinstance(output, str) else json.dumps(output, allow_nan=False)
    envelope = {"output": text}
    for key in ("tokensIn", "tokensOut", "costUsd"):
        if usage is None or key not in usage:
            continue
        value = usage[key]
        if value is not None and (isinstance(value, bool) or not isinstance(value, (float, int)) or value > 1.7976931348623157e308 or not math.isfinite(value) or value < 0 or (key != "costUsd" and (not isinstance(value, int) or value > 9007199254740991))):
            raise ValueError(f"adapter {key} must be a non-negative number or null")
        envelope[key] = value
    return envelope


def write_result(output, usage=None, stream=None):
    stream = sys.stdout if stream is None else stream
    stream.write(json.dumps(result(output, usage), allow_nan=False) + "\n")
