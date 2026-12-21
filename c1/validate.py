#!/usr/bin/env python3
"""C1 validation gate: check an intent file against the Teras Hub YANG module.

Steps: read the YAML intent -> convert it to YANG JSON (RFC 7951: each top-level key gets
the "teras-hub-intent:" prefix) -> run yanglint on it. Needs no credentials and no running
network; it only reads files (plus one temporary file that is deleted afterwards).

Usage (from the repo root, inside the pipeline image):
    python3 c1/validate.py [INTENT] [--emit-json PATH]

    INTENT            intent file (default: c1/intent/teras-hub.yaml)
    --emit-json PATH  also write the JSON given to yanglint to PATH, even when the intent
                      is invalid (for debugging). Nothing is written to the repo otherwise.

Exit codes: 0 = valid, 1 = invalid intent (YAML, duplicate key or YANG), 2 = the check could not run
(bad arguments, missing file, yanglint not installed). Anything but 0 means: stop.

C4 imports validate() and calls it first, before touching the network.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

import yaml

C1_DIR = os.path.dirname(os.path.abspath(__file__))
MODULE_NAME = "teras-hub-intent"
YANG_DIR = os.path.join(C1_DIR, "yang")
YANG_MODULE = os.path.join(YANG_DIR, MODULE_NAME + ".yang")
DEFAULT_INTENT = os.path.join(C1_DIR, "intent", "teras-hub.yaml")


class IntentError(Exception):
    """The intent file is not valid YAML, or has a value JSON cannot hold."""


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects a key repeated in the same mapping.

    Plain PyYAML silently keeps the last value, so "fail-mode: standalone" followed by
    "fail-mode: secure" would hide a change. Here it is an error naming the key and lines.
    """


def _construct_unique_mapping(loader, node, deep=False):
    first_line = {}
    for key_node, _value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            seen = key in first_line
        except TypeError:          # unhashable key: let PyYAML report it as usual
            continue
        line = key_node.start_mark.line + 1
        if seen:
            raise yaml.constructor.ConstructorError(
                "while reading a mapping", node.start_mark,
                f"found duplicate key {key!r} on line {line} (first used on line {first_line[key]})",
                key_node.start_mark)
        first_line[key] = line
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def load_yaml(path):
    """Read the intent file (duplicate keys rejected). The top level must be a mapping."""
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.load(f, Loader=UniqueKeyLoader)  # a SafeLoader subclass: no arbitrary objects
    except yaml.YAMLError as e:
        raise IntentError(f"not valid YAML: {e}") from e
    if not isinstance(data, dict):
        raise IntentError("the top level must be a mapping (underlay:, tenants:, ...)")
    return data


def _check_types(value, where):
    """Reject values JSON cannot hold (for example an unquoted date), naming where they are."""
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise IntentError(f"{where}: key {k!r} is not text (quote it)")
            _check_types(v, f"{where}/{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _check_types(v, f"{where}[{i}]")
    elif not (value is None or isinstance(value, (str, bool, int, float))):
        raise IntentError(f"{where}: value {value!r} is a {type(value).__name__}; quote it")


def to_json(data):
    """YAML data -> YANG JSON: add the module prefix to each top-level key."""
    _check_types(data, "")
    return {f"{MODULE_NAME}:{key}": value for key, value in data.items()}


def run_yanglint(json_path):
    """Validate a JSON file as configuration data. Returns (ok, yanglint output)."""
    cmd = ["yanglint", "-t", "config", "-p", YANG_DIR, YANG_MODULE, json_path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0, (result.stdout + result.stderr).strip()


def validate(intent_path=DEFAULT_INTENT, emit_json=None):
    """Check one intent file. Returns (ok, list of messages). Never touches the network."""
    try:
        doc = to_json(load_yaml(intent_path))
    except IntentError as e:
        return False, [f"{intent_path}: {e}"]
    text = json.dumps(doc, indent=2) + "\n"
    if emit_json:
        with open(emit_json, "w", encoding="utf-8") as f:
            f.write(text)
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        ok, output = run_yanglint(tmp)
    finally:
        os.remove(tmp)
    return ok, ([output] if output else [])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check a Teras Hub intent file against the YANG module.")
    parser.add_argument("intent", nargs="?", default=DEFAULT_INTENT, help="intent YAML file")
    parser.add_argument("--emit-json", metavar="PATH", help="also write the generated JSON to PATH")
    args = parser.parse_args(argv)

    if shutil.which("yanglint") is None:
        print("ERROR: yanglint not found; run this inside the pipeline image (c4/runner).", file=sys.stderr)
        return 2
    if not os.path.isfile(args.intent):
        print(f"ERROR: intent file not found: {args.intent}", file=sys.stderr)
        return 2

    ok, messages = validate(args.intent, args.emit_json)
    for m in messages:
        print(m)
    print(f"{'VALID' if ok else 'INVALID'}: {args.intent}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
