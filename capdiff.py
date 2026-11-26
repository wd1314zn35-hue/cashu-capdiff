#!/usr/bin/env python3
"""Compare advertised Cashu mint and melt limits in two saved NUT-06 responses."""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple


OPERATIONS = (("4", "mint"), ("5", "melt"))
MethodPair = Tuple[str, str]
Limits = Tuple[Optional[int], Optional[int]]


@dataclass
class Operation:
    disabled: Optional[bool] = None
    methods: Optional[Dict[MethodPair, Limits]] = None


def object_with_unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"invalid JSON number {value}")


def mapping(value, path):
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected an object")
    return value


def parse_limit(row, key, path):
    value = row.get(key)
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError(f"{path}.{key}: expected a nonnegative integer or null")
    return value


def read_operation(nuts, number):
    path = f"nuts.{number}"
    if number not in nuts:
        return Operation()
    item = mapping(nuts[number], path)
    disabled = item.get("disabled")
    if "disabled" in item and type(disabled) is not bool:
        raise ValueError(f"{path}.disabled: expected a boolean")
    if "methods" not in item:
        return Operation(disabled)
    if not isinstance(item["methods"], list):
        raise ValueError(f"{path}.methods: expected an array")
    methods = {}
    for i, row in enumerate(item["methods"]):
        location = f"{path}.methods[{i}]"
        mapping(row, location)
        method, unit = row.get("method"), row.get("unit")
        if not isinstance(method, str) or not re.fullmatch(r"[a-z0-9_-]+", method):
            raise ValueError(f"{location}.method: expected a lowercase payment method identifier")
        if not isinstance(unit, str) or not unit.strip() or unit != unit.strip() or not unit.isprintable():
            raise ValueError(f"{location}.unit: expected a nonempty, printable unit without surrounding spaces")
        key = method, unit
        if key in methods:
            raise ValueError(f"{location}: duplicate method/unit {method}/{unit}")
        low = parse_limit(row, "min_amount", location)
        high = parse_limit(row, "max_amount", location)
        if low is not None and high is not None and low > high:
            raise ValueError(f"{location}: min_amount exceeds max_amount")
        methods[key] = (low, high)
    return Operation(disabled, methods)


def load_snapshot(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"),
                          object_pairs_hook=object_with_unique_keys, parse_constant=reject_constant)
        mapping(data, "snapshot")
        if "nuts" not in data and any(k in data for k in ("error", "detail", "code")):
            raise ValueError("appears to be an error response, not mint information")
        nuts = mapping(data.get("nuts", {}), "nuts")
        pubkey = data.get("pubkey")
        if pubkey is not None and (not isinstance(pubkey, str) or not re.fullmatch(r"(?:[a-fA-F0-9]{2})+", pubkey)):
            raise ValueError("pubkey: expected hex-encoded bytes")
        return pubkey, {number: read_operation(nuts, number) for number, _ in OPERATIONS}
    except (ValueError, OSError, RecursionError) as error:
        raise ValueError(f"{path}: {error}") from error


def describe_route(operation, pair):
    if operation.methods is None:
        return {"listing": "unknown"}
    if pair not in operation.methods:
        return {"listing": "not_advertised"}
    low, high = operation.methods[pair]
    return {"listing": "advertised", "min_amount": low, "max_amount": high}


def amount_status(disabled, route, amount):
    if route["listing"] == "not_advertised":
        return "not_advertised"
    if disabled is True:
        return "disabled"
    if route["listing"] != "advertised":
        return route["listing"]
    low, high = route["min_amount"], route["max_amount"]
    if low is not None and amount < low:
        return "below_min"
    if high is not None and amount > high:
        return "above_max"
    if disabled is None or low is None or high is None:
        return "unknown"
    return "within_limits"


def amount_probes(old_op, old, new_op, new, requested):
    def outcome(amount):
        return amount_status(old_op.disabled, old, amount), amount_status(new_op.disabled, new, amount)

    # One witness for each distinct change, plus every explicit wallet probe.
    candidates = {1}
    for route in (old, new):
        for key in ("min_amount", "max_amount"):
            bound = route.get(key)
            if bound is not None:
                candidates.update(n for n in (bound - 1, bound, bound + 1) if n >= 1)
                if bound == 0:
                    candidates.add(0)
    shown = set(requested)
    seen = {outcome(amount) for amount in requested}
    for amount in sorted(candidates):
        states = outcome(amount)
        if states[0] != states[1] and states not in seen:
            seen.add(states)
            shown.add(amount)
    results = []
    for amount in sorted(shown):
        before, after = outcome(amount)
        results.append({"amount": amount, "before": before, "after": after,
                        "source": "requested" if amount in requested else "boundary"})
    return results


def interpret_probe(raw):
    try:
        method, unit, value = raw.split(":")
        if not re.fullmatch(r"[a-z0-9_-]+", method) or not unit.strip() or unit != unit.strip() or not unit.isprintable():
            raise ValueError
        if not re.fullmatch(r"[0-9]+", value):
            raise ValueError
        return (method, unit), int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("probe must be METHOD:UNIT:NONNEGATIVE_INTEGER") from error


def compare(before, after, probes):
    old_id, old_ops = before
    new_id, new_ops = after
    if old_id and new_id and old_id.lower() != new_id.lower():
        raise ValueError("mint pubkeys differ; select snapshots of the same mint")
    result = {"schema_version": 1, "identity": "matching_pubkeys" if old_id and new_id else "unverified",
              "changed": False, "operations": []}
    for number, name in OPERATIONS:
        old_op, new_op = old_ops[number], new_ops[number]
        old_known, new_known = old_op.methods is not None, new_op.methods is not None
        op = {"nut": number, "operation": name,
              "disabled": {"before": old_op.disabled, "after": new_op.disabled},
              "method_list_known": {"before": old_known, "after": new_known}, "routes": []}
        changed = old_op.disabled != new_op.disabled or old_known != new_known
        pairs = set(old_op.methods or {}) | set(new_op.methods or {}) | set(probes)
        for method, unit in sorted(pairs):
            pair = method, unit
            old, new = describe_route(old_op, pair), describe_route(new_op, pair)
            samples = amount_probes(old_op, old, new_op, new, probes.get(pair, set()))
            route_changed = old != new
            if route_changed or samples:
                op["routes"].append({"method": method, "unit": unit, "before": old, "after": new,
                                     "route_changed": route_changed, "probes": samples})
            changed |= route_changed
        op["changed"] = changed
        result["changed"] |= changed
        result["operations"].append(op)
    return result


def show_route(route):
    if route["listing"] != "advertised":
        return route["listing"]
    low, high = (route[key] if route[key] is not None else "?" for key in ("min_amount", "max_amount"))
    return f"advertised [{low}..{high}]"


def render(report):
    lines = [("Capability advertisement changed" if report["changed"] else "No tracked change")
             + f" | identity: {report['identity']}"]
    for operation in report["operations"]:
        lines.append(f"NUT-{int(operation['nut']):02} {operation['operation']}")
        for key, label in (("disabled", "disabled"), ("method_list_known", "method list known")):
            field = operation[key]
            values = ["?" if v is None else str(v).lower() for v in (field["before"], field["after"])]
            lines.append(f"  {label}: {values[0]} -> {values[1]}")
        for route in operation["routes"]:
            lines.append(f"  {route['method']}/{route['unit']}: "
                         f"{show_route(route['before'])} -> {show_route(route['after'])}")
            for probe in route["probes"]:
                lines.append(f"    {probe['amount']} {route['unit']}: {probe['before']} -> {probe['after']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="earlier GET /v1/info JSON file")
    parser.add_argument("after", type=Path, help="later GET /v1/info JSON file")
    parser.add_argument("--probe", action="append", type=interpret_probe, default=[], metavar="METHOD:UNIT:AMOUNT",
                        help="evaluate an exact sample for both mint and melt; repeatable")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    probes = {}
    for pair, amount in args.probe:
        probes.setdefault(pair, set()).add(amount)
    try:
        report = compare(load_snapshot(args.before), load_snapshot(args.after), probes)
    except ValueError as error:
        print(f"cashu-capdiff: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=True) if args.format == "json" else render(report))
    return int(report["changed"])


if __name__ == "__main__":
    sys.exit(main())
