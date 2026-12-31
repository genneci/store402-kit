"""Offline command-line demo and fixture checker for Store402 Kit."""

import argparse
import base64
import json
import os
import stat
import sys

from .validate import (
    _JsonRejected,
    _check_json_depth,
    _object_without_duplicate_keys,
    _parse_json_float,
    _parse_json_int,
    _reject_json_constant,
    validate_fixture,
)


MAX_INPUT_BYTES = 64 * 1024
_INPUT_FILE_MESSAGE = "Input must be a readable regular local file."
_INPUT_TOO_LARGE_MESSAGE = "Input exceeds the 64 KiB limit."


class _InputFailure(Exception):
    """A fixed-code input error that never contains the input path or data."""

    def __init__(self, code, message):
        super().__init__(code)
        self.code = code
        self.message = message


def _synthetic_fixture():
    payload = {
        "x402Version": 2,
        "resource": {"url": "https://example.invalid/resource"},
        "accepts": [
            {
                "scheme": "exact",
                "network": "eip155:example",
                "amount": "1000",
                "asset": "public-placeholder-asset",
                "payTo": "public-placeholder-recipient",
                "maxTimeoutSeconds": 60,
                "extra": {"synthetic": True},
            }
        ],
        "extensions": {"synthetic": True},
    }
    raw_payload = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    encoded = base64.b64encode(raw_payload).decode("ascii")
    return {
        "status": 402,
        "headers": [["PAYMENT-REQUIRED", encoded]],
        "expected": {
            "scheme": "exact",
            "network": "eip155:example",
            "asset": "public-placeholder-asset",
            "payTo": "public-placeholder-recipient",
            "amount": 1000,
        },
    }


def _read_local_file(path):
    """Read at most 64 KiB from a regular file without following symlinks."""
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            raise _InputFailure("input_error", _INPUT_FILE_MESSAGE)
        if info.st_size > MAX_INPUT_BYTES:
            raise _InputFailure("input_too_large", _INPUT_TOO_LARGE_MESSAGE)

        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise _InputFailure("input_error", _INPUT_FILE_MESSAGE)
            if info.st_size > MAX_INPUT_BYTES:
                raise _InputFailure("input_too_large", _INPUT_TOO_LARGE_MESSAGE)

            chunks = []
            total = 0
            while True:
                remaining = MAX_INPUT_BYTES + 1 - total
                if remaining <= 0:
                    raise _InputFailure("input_too_large", _INPUT_TOO_LARGE_MESSAGE)
                chunk = os.read(descriptor, min(4096, remaining))
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_INPUT_BYTES:
                    raise _InputFailure("input_too_large", _INPUT_TOO_LARGE_MESSAGE)
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            os.close(descriptor)
    except _InputFailure:
        raise
    except (OSError, TypeError, ValueError):
        raise _InputFailure("input_error", _INPUT_FILE_MESSAGE)


def _parse_input_json(raw):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _InputFailure("invalid_utf8", "Input is not valid UTF-8.")

    try:
        _check_json_depth(text)
        return json.loads(
            text,
            object_pairs_hook=_object_without_duplicate_keys,
            parse_constant=_reject_json_constant,
            parse_int=_parse_json_int,
            parse_float=_parse_json_float,
        )
    except _JsonRejected as error:
        messages = {
            "duplicate_json_key": "Duplicate JSON object keys are not allowed.",
            "nonfinite_json_number": "Non-finite JSON numbers are not allowed.",
            "json_too_large": "Input JSON exceeds the structured size limits.",
            "json_too_deep": "Input JSON exceeds the nesting depth limit.",
            "invalid_json": "Input is not valid JSON.",
        }
        raise _InputFailure(
            error.code,
            messages.get(error.code, "Input is not valid JSON."),
        )
    except RecursionError:
        raise _InputFailure("json_too_deep", "Input JSON exceeds the nesting depth limit.")
    except (json.JSONDecodeError, ValueError, OverflowError):
        raise _InputFailure("invalid_json", "Input is not valid JSON.")


def _error_report(code, message):
    return {
        "valid": False,
        "issues": [{"code": code, "path": "$", "message": message}],
        "acceptance_count": 0,
    }


def _emit_report(report, json_output):
    if json_output:
        sys.stdout.write(
            json.dumps(
                report,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            )
            + "\n"
        )
        return

    sys.stdout.write("valid: {}\n".format("true" if report["valid"] else "false"))
    sys.stdout.write("acceptance_count: {}\n".format(report["acceptance_count"]))
    for issue in report["issues"]:
        sys.stdout.write(
            "issue {code} {path} {message}\n".format(
                code=issue["code"],
                path=issue["path"],
                message=issue["message"],
            )
        )


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="python3 -m store402_kit",
        description="Offline structural preflight checks for synthetic x402 v2 fixtures.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo_parser = subparsers.add_parser("demo", help="validate a synthetic fixture")
    demo_parser.add_argument("--json", action="store_true", dest="json_output")

    subparsers.add_parser("sample", help="print the synthetic fixture JSON")

    check_parser = subparsers.add_parser("check", help="validate a local fixture JSON file")
    check_parser.add_argument("file", metavar="FILE")
    check_parser.add_argument("--json", action="store_true", dest="json_output")
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)

    if args.command == "sample":
        sys.stdout.write(
            json.dumps(
                _synthetic_fixture(),
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            )
            + "\n"
        )
        return 0

    if args.command == "demo":
        report = validate_fixture(_synthetic_fixture())
        _emit_report(report, args.json_output)
        return 0 if report["valid"] else 1

    try:
        raw = _read_local_file(args.file)
        fixture = _parse_input_json(raw)
    except _InputFailure as error:
        report = _error_report(error.code, error.message)
        _emit_report(report, args.json_output)
        return 2

    report = validate_fixture(fixture)
    _emit_report(report, args.json_output)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
