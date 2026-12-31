"""Offline structural preflight validation for x402 v2 HTTP fixtures.

Only local fixture dictionaries are examined. This module does not fetch
resources, assess chain validity, settle payments, or establish full protocol
compliance.
"""

import base64
import binascii
import json
import math
import re
from urllib.parse import urlsplit


MAX_ENCODED_BYTES = 8190
MAX_JSON_BYTES = 8190
MAX_JSON_DEPTH = 32
MAX_AMOUNT_DIGITS = 78
MAX_JSON_INT_DIGITS = 128
MAX_JSON_FLOAT_CHARS = 256

_CAIP2_RE = re.compile(r"[-a-z0-9]{3,8}:[-a-zA-Z0-9]{1,32}")
_ASCII_DIGITS_RE = re.compile(r"[0-9]+")
_HTTP_TOKEN_RE = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_MAX_ATOMIC_INT = 10 ** MAX_AMOUNT_DIGITS - 1
_IDENTITY_FIELDS = ("scheme", "network", "asset", "payTo")


class _JsonRejected(Exception):
    """An internal, fixed-code JSON rejection."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _issue(issues, code, path, message):
    issues.append({"code": code, "path": path, "message": message})


def _report(issues, acceptance_count):
    return {
        "valid": not issues,
        "issues": issues,
        "acceptance_count": acceptance_count,
    }


def _object_without_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _JsonRejected("duplicate_json_key")
        result[key] = value
    return result


def _reject_json_constant(_text):
    raise _JsonRejected("nonfinite_json_number")


def _parse_json_int(text):
    if len(text.lstrip("-")) > MAX_JSON_INT_DIGITS:
        raise _JsonRejected("json_too_large")
    try:
        return int(text)
    except (ValueError, OverflowError):
        raise _JsonRejected("invalid_json")


def _parse_json_float(text):
    if len(text) > MAX_JSON_FLOAT_CHARS:
        raise _JsonRejected("json_too_large")
    try:
        value = float(text)
    except (ValueError, OverflowError):
        raise _JsonRejected("invalid_json")
    if not math.isfinite(value):
        raise _JsonRejected("nonfinite_json_number")
    return value


def _check_json_depth(text):
    """Reject excessive nesting before the recursive JSON decoder sees it."""
    depth = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise _JsonRejected("json_too_deep")
        elif char in "]}":
            if depth:
                depth -= 1


def _decode_payload(value, header_path):
    """Return (payload, None) or (None, fixed issue tuple)."""
    if not isinstance(value, str):
        return None, (
            "invalid_base64",
            header_path,
            "PAYMENT-REQUIRED must be a standard base64 string.",
        )

    # Check the character count first so an oversized Python string is not
    # copied into a temporary encoded buffer.
    if len(value) > MAX_ENCODED_BYTES:
        return None, (
            "header_too_large",
            header_path,
            "PAYMENT-REQUIRED exceeds the encoded byte limit.",
        )
    try:
        if len(value.encode("utf-8")) > MAX_ENCODED_BYTES:
            return None, (
                "header_too_large",
                header_path,
                "PAYMENT-REQUIRED exceeds the encoded byte limit.",
            )
        encoded = value.encode("ascii")
    except UnicodeError:
        return None, (
            "invalid_base64",
            header_path,
            "PAYMENT-REQUIRED must be ASCII standard base64.",
        )

    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None, (
            "invalid_base64",
            header_path,
            "PAYMENT-REQUIRED is not strict standard base64.",
        )

    # validate=True checks the alphabet and padding syntax. Re-encoding also
    # rejects non-canonical pad bits and other alternate encodings.
    if base64.b64encode(decoded) != encoded:
        return None, (
            "invalid_base64",
            header_path,
            "PAYMENT-REQUIRED is not canonical standard base64.",
        )

    if len(decoded) > MAX_JSON_BYTES:
        return None, (
            "json_too_large",
            "$",
            "Decoded JSON exceeds the byte limit.",
        )

    try:
        text = decoded.decode("utf-8")
    except UnicodeDecodeError:
        return None, (
            "invalid_utf8",
            header_path,
            "Decoded PAYMENT-REQUIRED is not UTF-8.",
        )

    try:
        _check_json_depth(text)
        payload = json.loads(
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
            "json_too_large": "Decoded JSON exceeds the structured size limits.",
            "json_too_deep": "Decoded JSON exceeds the nesting depth limit.",
            "invalid_json": "Decoded payload is not valid JSON.",
        }
        return None, (
            error.code,
            "$",
            messages.get(error.code, "Decoded payload is not valid JSON."),
        )
    except RecursionError:
        return None, (
            "json_too_deep",
            "$",
            "Decoded JSON exceeds the nesting depth limit.",
        )
    except (json.JSONDecodeError, ValueError, OverflowError):
        return None, (
            "invalid_json",
            "$",
            "Decoded payload is not valid JSON.",
        )

    return payload, None


def _nonempty_string(value):
    return isinstance(value, str) and bool(value.strip())


def _is_caip2(value):
    return isinstance(value, str) and _CAIP2_RE.fullmatch(value) is not None


def _amount_value(value):
    """Return an atomic integer, or None for an invalid amount string."""
    if not isinstance(value, str) or not value:
        return None
    if len(value) > MAX_AMOUNT_DIGITS:
        return None
    if _ASCII_DIGITS_RE.fullmatch(value) is None:
        return None
    try:
        number = int(value)
    except (ValueError, OverflowError):
        return None
    if number > _MAX_ATOMIC_INT:
        return None
    return number


def _valid_atomic_int(value):
    # bool is an int subclass, so its exact type must be checked.
    return type(value) is int and 0 <= value <= _MAX_ATOMIC_INT


def _valid_resource_url(value):
    if not isinstance(value, str) or not value:
        return False
    if any(ord(char) < 32 or ord(char) == 127 or char.isspace() for char in value):
        return False
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in ("http", "https"):
            return False
        if not parsed.netloc or not parsed.hostname:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        # Accessing port also rejects malformed and out-of-range ports.
        parsed.port
    except (ValueError, UnicodeError):
        return False
    return True


def _validate_optional_dict(container, field, path, issues):
    if field in container and not isinstance(container[field], dict):
        _issue(
            issues,
            "invalid_" + field,
            path + "/" + field,
            field + " must be an object when present.",
        )


def _validate_acceptance(acceptance, index, issues):
    path = "/accepts/{}".format(index)
    if not isinstance(acceptance, dict):
        _issue(
            issues,
            "invalid_acceptance",
            path,
            "Each acceptance must be an object.",
        )
        return

    scheme = acceptance.get("scheme")
    if not isinstance(scheme, str) or not scheme:
        _issue(
            issues,
            "invalid_scheme",
            path + "/scheme",
            "Acceptance scheme must be a nonempty string.",
        )
    elif scheme != "exact":
        _issue(
            issues,
            "unsupported_scheme",
            path + "/scheme",
            "Unsupported acceptance scheme; only 'exact' is supported.",
        )

    if not _is_caip2(acceptance.get("network")):
        _issue(
            issues,
            "invalid_network",
            path + "/network",
            "Acceptance network must be a syntactically valid CAIP-2 identifier.",
        )

    if _amount_value(acceptance.get("amount")) is None:
        _issue(
            issues,
            "invalid_amount",
            path + "/amount",
            "Amount must be a bounded nonnegative ASCII digit string.",
        )

    for field, code in (("asset", "invalid_asset"), ("payTo", "invalid_pay_to")):
        if not _nonempty_string(acceptance.get(field)):
            _issue(
                issues,
                code,
                path + "/" + field,
                field + " must be a nonempty string.",
            )

    timeout = acceptance.get("maxTimeoutSeconds")
    if type(timeout) is not int or timeout <= 0:
        _issue(
            issues,
            "invalid_max_timeout",
            path + "/maxTimeoutSeconds",
            "maxTimeoutSeconds must be a positive integer, not a boolean.",
        )

    _validate_optional_dict(acceptance, "extra", path, issues)
    _validate_optional_dict(acceptance, "extensions", path, issues)


def _validate_payload(payload, issues):
    if not isinstance(payload, dict):
        _issue(
            issues,
            "invalid_payment_required",
            "$",
            "Decoded PaymentRequired must be a JSON object.",
        )
        return [], 0

    version = payload.get("x402Version")
    if type(version) is not int or version != 2:
        _issue(
            issues,
            "invalid_version",
            "/x402Version",
            "PaymentRequired x402Version must be the integer 2, not a boolean.",
        )

    resource = payload.get("resource")
    if not isinstance(resource, dict):
        _issue(
            issues,
            "invalid_resource",
            "/resource",
            "resource must be an object containing url.",
        )
    else:
        if not _valid_resource_url(resource.get("url")):
            _issue(
                issues,
                "invalid_resource_url",
                "/resource/url",
                "resource.url must be an absolute HTTP(S) URL without userinfo.",
            )
        for field, code in (
            ("description", "invalid_resource_description"),
            ("mimeType", "invalid_resource_mime_type"),
        ):
            if field in resource and not isinstance(resource[field], str):
                _issue(
                    issues,
                    code,
                    "/resource/" + field,
                    "resource." + field + " must be a string when present.",
                )
        if "iconUrl" in resource and not _valid_resource_url(resource["iconUrl"]):
            _issue(
                issues,
                "invalid_resource_icon_url",
                "/resource/iconUrl",
                "resource.iconUrl must be an absolute HTTP(S) URL without userinfo.",
            )

    accepts_value = payload.get("accepts")
    if not isinstance(accepts_value, list) or not accepts_value:
        _issue(
            issues,
            "invalid_accepts",
            "/accepts",
            "accepts must be a nonempty array.",
        )
        accepts = accepts_value if isinstance(accepts_value, list) else []
    else:
        accepts = accepts_value
        for index, acceptance in enumerate(accepts):
            _validate_acceptance(acceptance, index, issues)

    if "error" in payload and not isinstance(payload["error"], str):
        _issue(issues, "invalid_error", "/error", "error must be a string when present.")

    _validate_optional_dict(payload, "extra", "", issues)
    _validate_optional_dict(payload, "extensions", "", issues)
    return accepts, len(accepts)


def _validate_expected(expected, accepts, issues):
    if not isinstance(expected, dict):
        _issue(
            issues,
            "invalid_expected",
            "/expected",
            "expected must be an object when present.",
        )
        return

    shape_valid = True
    for field in _IDENTITY_FIELDS:
        if field not in expected:
            _issue(
                issues,
                "invalid_expected",
                "/expected/" + field,
                "Expected policy is missing a required identity field.",
            )
            shape_valid = False

    if "scheme" in expected:
        scheme = expected["scheme"]
        if not isinstance(scheme, str) or not scheme:
            _issue(
                issues,
                "invalid_expected",
                "/expected/scheme",
                "Expected scheme must be a nonempty string.",
            )
            shape_valid = False
        elif scheme != "exact":
            _issue(
                issues,
                "unsupported_scheme",
                "/expected/scheme",
                "Unsupported expected scheme; only 'exact' is supported.",
            )
            shape_valid = False

    if "network" in expected and not _is_caip2(expected["network"]):
        _issue(
            issues,
            "invalid_network",
            "/expected/network",
            "Expected network must be a syntactically valid CAIP-2 identifier.",
        )
        shape_valid = False

    for field in ("asset", "payTo"):
        if field in expected and not _nonempty_string(expected[field]):
            _issue(
                issues,
                "invalid_expected",
                "/expected/" + field,
                "Expected " + field + " must be a nonempty string.",
            )
            shape_valid = False

    price_fields = [field for field in ("amount", "max_amount") if field in expected]
    if len(price_fields) != 1:
        _issue(
            issues,
            "invalid_expected",
            "/expected",
            "Expected policy must contain exactly one of amount or max_amount.",
        )
        shape_valid = False
        price_field = "amount"
    else:
        price_field = price_fields[0]
        if not _valid_atomic_int(expected[price_field]):
            _issue(
                issues,
                "invalid_expected_amount",
                "/expected/" + price_field,
                "Expected atomic price must be a bounded nonnegative integer, not a boolean.",
            )
            shape_valid = False

    if not shape_valid:
        return

    # Identity fields, including network, must all match before price is
    # considered. Thus a price on another network can never be substituted.
    same_identity = [
        acceptance
        for acceptance in accepts
        if isinstance(acceptance, dict)
        and all(acceptance.get(field) == expected[field] for field in _IDENTITY_FIELDS)
    ]

    if same_identity:
        amounts = [
            _amount_value(acceptance.get("amount"))
            for acceptance in same_identity
        ]
        amounts = [amount for amount in amounts if amount is not None]
        if price_field == "amount":
            price_ok = any(amount == expected["amount"] for amount in amounts)
            mismatch_code = "expected_amount_mismatch"
        else:
            # max_amount is a policy ceiling; amount remains an exact match.
            price_ok = any(amount <= expected["max_amount"] for amount in amounts)
            mismatch_code = "expected_max_amount_mismatch"
        if not price_ok:
            _issue(
                issues,
                mismatch_code,
                "/expected/" + price_field,
                "No acceptance with the exact expected identity satisfies the atomic price policy.",
            )
        return

    # Give a useful network-specific diagnostic when the other identity
    # fields match only on a different network.
    non_network_fields = ("scheme", "asset", "payTo")
    network_present = any(
        isinstance(acceptance, dict)
        and acceptance.get("network") == expected["network"]
        for acceptance in accepts
    )
    route_on_other_network = any(
        isinstance(acceptance, dict)
        and acceptance.get("network") != expected["network"]
        and all(acceptance.get(field) == expected[field] for field in non_network_fields)
        for acceptance in accepts
    )
    if route_on_other_network and not network_present:
        _issue(
            issues,
            "expected_network_mismatch",
            "/expected/network",
            "No acceptance matches the expected network and policy identity.",
        )
    else:
        _issue(
            issues,
            "expected_mismatch",
            "/expected",
            "No acceptance exactly matches the expected policy identity.",
        )


def validate_fixture(fixture):
    """Return an offline structural report for one local fixture dictionary.

    Issues are objects with stable ``code``, ``path``, and fixed ``message``
    fields. Raw header values and payload values are never copied into issues.
    ``acceptance_count`` is the number of entries in a decoded accepts array.
    """
    issues = []
    acceptance_count = 0

    if not isinstance(fixture, dict):
        _issue(
            issues,
            "invalid_fixture",
            "$",
            "Fixture must be a dictionary.",
        )
        return _report(issues, acceptance_count)

    status = fixture.get("status")
    if type(status) is not int or status != 402:
        _issue(
            issues,
            "invalid_status",
            "/status",
            "Fixture status must be the integer 402.",
        )

    payment_header = None
    headers = fixture.get("headers")
    if not isinstance(headers, list):
        _issue(
            issues,
            "invalid_headers",
            "/headers",
            "headers must be a list of [name, value] pairs.",
        )
    else:
        payment_headers = []
        for index, pair in enumerate(headers):
            path = "/headers/{}".format(index)
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                _issue(
                    issues,
                    "invalid_header",
                    path,
                    "Each header must be a [name, value] pair.",
                )
                continue
            name, value = pair
            if not isinstance(name, str) or not isinstance(value, str):
                _issue(
                    issues,
                    "invalid_header",
                    path,
                    "Header names and values must be strings.",
                )
                continue
            if re.fullmatch(r"[!#$%&\x27*+.^_`|~0-9A-Za-z-]+", name) is None:
                _issue(
                    issues,
                    "invalid_header_name",
                    path,
                    "Header name must be an HTTP token.",
                )
            has_crlf = any(char in name or char in value for char in ("\r", "\n"))
            if has_crlf:
                _issue(
                    issues,
                    "header_crlf",
                    path,
                    "Header names and values must not contain CR or LF.",
                )
            if name.lower() == "payment-required":
                payment_headers.append((index, value, has_crlf))

        if not payment_headers:
            _issue(
                issues,
                "missing_payment_required",
                "/headers",
                "Exactly one case-insensitive PAYMENT-REQUIRED header is required.",
            )
        elif len(payment_headers) > 1:
            _issue(
                issues,
                "duplicate_header",
                "/headers",
                "Duplicate PAYMENT-REQUIRED headers are not allowed.",
            )
        elif not payment_headers[0][2]:
            payment_header = (payment_headers[0][0], payment_headers[0][1])

    if payment_header is not None:
        index, value = payment_header
        payload, error = _decode_payload(value, "/headers/{}".format(index))
        if error is not None:
            _issue(issues, *error)
        else:
            accepts, acceptance_count = _validate_payload(payload, issues)
            if "expected" in fixture:
                _validate_expected(fixture["expected"], accepts, issues)
    elif "expected" in fixture and not isinstance(fixture["expected"], dict):
        _issue(
            issues,
            "invalid_expected",
            "/expected",
            "expected must be an object when present.",
        )

    return _report(issues, acceptance_count)


# A concise alias for callers that prefer validate.validate(fixture).
validate = validate_fixture

__all__ = ["validate_fixture", "validate"]
