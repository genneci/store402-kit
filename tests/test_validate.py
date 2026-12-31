import base64
import json
import unittest

from store402_kit.validate import (
    MAX_ENCODED_BYTES,
    MAX_JSON_DEPTH,
    validate_fixture,
)


def valid_payload():
    """Build only synthetic, public placeholder data."""
    return {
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


def expected_policy(**changes):
    policy = {
        "scheme": "exact",
        "network": "eip155:example",
        "asset": "public-placeholder-asset",
        "payTo": "public-placeholder-recipient",
        "amount": 1000,
    }
    policy.update(changes)
    return policy


def fixture_for_raw(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    encoded = base64.b64encode(raw).decode("ascii")
    return {
        "status": 402,
        "headers": [["PAYMENT-REQUIRED", encoded]],
    }


def fixture_for(payload):
    raw = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    return fixture_for_raw(raw)


class ValidateFixtureTests(unittest.TestCase):
    def assertCode(self, result, code):
        self.assertFalse(result["valid"], result)
        self.assertIn(code, [issue["code"] for issue in result["issues"]])
        for issue in result["issues"]:
            self.assertIsInstance(issue["path"], str)
            self.assertIsInstance(issue["message"], str)

    def assertInvalid(self, result):
        self.assertFalse(result["valid"], result)
        self.assertTrue(result["issues"], result)
        for issue in result["issues"]:
            self.assertIsInstance(issue["code"], str)
            self.assertIsInstance(issue["path"], str)
            self.assertIsInstance(issue["message"], str)

    def test_valid_fixture_and_expected_amount(self):
        fixture = fixture_for(valid_payload())
        fixture["expected"] = expected_policy()
        result = validate_fixture(fixture)
        self.assertTrue(result["valid"], result)
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["acceptance_count"], 1)

    def test_expected_max_amount(self):
        fixture = fixture_for(valid_payload())
        policy = expected_policy()
        del policy["amount"]
        policy["max_amount"] = 1000
        fixture["expected"] = policy
        result = validate_fixture(fixture)
        self.assertTrue(result["valid"], result)

    def test_bad_status(self):
        fixture = fixture_for(valid_payload())
        fixture["status"] = 200
        self.assertCode(validate_fixture(fixture), "invalid_status")

    def test_bad_base64(self):
        fixture = fixture_for(valid_payload())
        fixture["headers"][0][1] = "not*standard*base64"
        self.assertCode(validate_fixture(fixture), "invalid_base64")

    def test_invalid_utf8(self):
        fixture = fixture_for_raw(b"\xff")
        self.assertCode(validate_fixture(fixture), "invalid_utf8")

    def test_duplicate_header(self):
        fixture = fixture_for(valid_payload())
        encoded = fixture["headers"][0][1]
        fixture["headers"].append(["payment-required", encoded])
        result = validate_fixture(fixture)
        self.assertCode(result, "duplicate_header")
        self.assertNotIn(encoded, str(result))

    def test_duplicate_json_key(self):
        raw = json.dumps(valid_payload(), separators=(",", ":"))
        needle = '{"x402Version":2'
        self.assertTrue(raw.startswith(needle))
        raw = raw.replace(needle, '{"x402Version":2,"x402Version":2', 1)
        self.assertCode(validate_fixture(fixture_for_raw(raw)), "duplicate_json_key")

    def test_boolean_fields_are_not_integers(self):
        for field in ("x402Version", "maxTimeoutSeconds"):
            with self.subTest(field=field):
                payload = valid_payload()
                if field == "x402Version":
                    payload[field] = True
                    code = "invalid_version"
                else:
                    payload["accepts"][0][field] = True
                    code = "invalid_max_timeout"
                self.assertCode(validate_fixture(fixture_for(payload)), code)

    def test_wrong_x402_version_is_rejected(self):
        payload = valid_payload()
        payload["x402Version"] = 1
        result = validate_fixture(fixture_for(payload))
        self.assertCode(result, "invalid_version")
        self.assertIn("/x402Version", [issue["path"] for issue in result["issues"]])

    def test_old_version_field_does_not_replace_x402_version(self):
        payload = valid_payload()
        payload["version"] = payload.pop("x402Version")
        result = validate_fixture(fixture_for(payload))
        self.assertCode(result, "invalid_version")
        self.assertIn("/x402Version", [issue["path"] for issue in result["issues"]])

    def test_malformed_http_header_name_is_rejected(self):
        fixture = fixture_for(valid_payload())
        fixture["headers"].append(["Bad Header", "synthetic"])
        self.assertInvalid(validate_fixture(fixture))

    def test_invalid_optional_resource_strings_are_rejected(self):
        for field, value in (("description", 7), ("mimeType", ["text/plain"])):
            with self.subTest(field=field):
                payload = valid_payload()
                payload["resource"][field] = value
                self.assertInvalid(validate_fixture(fixture_for(payload)))

    def test_icon_url_userinfo_is_rejected(self):
        payload = valid_payload()
        payload["resource"]["iconUrl"] = "https://user@example.invalid/icon.png"
        self.assertInvalid(validate_fixture(fixture_for(payload)))

    def test_nonstring_root_error_is_rejected(self):
        payload = valid_payload()
        payload["error"] = {"synthetic": True}
        self.assertInvalid(validate_fixture(fixture_for(payload)))

    def test_unsupported_scheme(self):
        payload = valid_payload()
        payload["accepts"][0]["scheme"] = "unsupported-example"
        self.assertCode(validate_fixture(fixture_for(payload)), "unsupported_scheme")

    def test_expected_network_mismatch(self):
        fixture = fixture_for(valid_payload())
        fixture["expected"] = expected_policy(network="eip155:other")
        self.assertCode(validate_fixture(fixture), "expected_network_mismatch")

    def test_expected_price_mismatch(self):
        fixture = fixture_for(valid_payload())
        fixture["expected"] = expected_policy(amount=999)
        self.assertCode(validate_fixture(fixture), "expected_amount_mismatch")

    def test_too_large_header(self):
        fixture = fixture_for(valid_payload())
        fixture["headers"][0][1] = "A" * (MAX_ENCODED_BYTES + 1)
        self.assertCode(validate_fixture(fixture), "header_too_large")

    def test_nonfinite_json_number(self):
        payload = valid_payload()
        payload["extensions"] = {"not_finite": float("nan")}
        raw = json.dumps(payload, separators=(",", ":"), allow_nan=True)
        self.assertCode(validate_fixture(fixture_for_raw(raw)), "nonfinite_json_number")

    def test_deep_json_is_rejected(self):
        payload = valid_payload()
        nested = 0
        for _ in range(MAX_JSON_DEPTH + 1):
            nested = [nested]
        payload["extensions"] = {"nested": nested}
        self.assertCode(validate_fixture(fixture_for(payload)), "json_too_deep")

    def test_crlf_is_rejected(self):
        fixture = fixture_for(valid_payload())
        fixture["headers"][0][1] += "\r\n"
        self.assertCode(validate_fixture(fixture), "header_crlf")

    def test_userinfo_url_is_rejected(self):
        payload = valid_payload()
        payload["resource"]["url"] = "https://user@example.invalid/resource"
        self.assertCode(validate_fixture(fixture_for(payload)), "invalid_resource_url")


if __name__ == "__main__":
    unittest.main()
