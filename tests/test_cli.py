import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SECRET = "synthetic-secret-marker"


def run_cli(*args):
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONHASHSEED"] = "0"
    return subprocess.run(
        [sys.executable, "-m", "store402_kit", *args],
        cwd=str(ROOT),
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=15,
        check=False,
    )


class CliTests(unittest.TestCase):
    def assertJsonReport(self, result, returncode):
        self.assertEqual(
            result.returncode,
            returncode,
            msg="stdout={!r} stderr={!r}".format(result.stdout, result.stderr),
        )
        try:
            report = json.loads(result.stdout)
        except (TypeError, ValueError) as error:
            self.fail("CLI did not emit JSON: {}".format(error))
        self.assertEqual(set(report), {"valid", "issues", "acceptance_count"})
        return report

    def assertInputError(self, result, code, *forbidden):
        report = self.assertJsonReport(result, 2)
        self.assertFalse(report["valid"])
        self.assertEqual(report["acceptance_count"], 0)
        self.assertIn(code, [issue["code"] for issue in report["issues"]])
        output = result.stdout + result.stderr
        for value in forbidden:
            self.assertNotIn(str(value), output)

    def sample(self):
        result = run_cli("sample")
        self.assertEqual(
            result.returncode,
            0,
            msg="stdout={!r} stderr={!r}".format(result.stdout, result.stderr),
        )
        return result, json.loads(result.stdout)

    def test_demo_json_is_valid(self):
        result = run_cli("demo", "--json")
        report = self.assertJsonReport(result, 0)
        self.assertTrue(report["valid"])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["acceptance_count"], 1)

    def test_sample_is_deterministic_and_check_accepts_it(self):
        first = run_cli("sample")
        second = run_cli("sample")
        self.assertEqual(first.returncode, 0, msg=first.stderr)
        self.assertEqual(second.returncode, 0, msg=second.stderr)
        self.assertEqual(first.stdout, second.stdout)

        fixture = json.loads(first.stdout)
        self.assertEqual(fixture["status"], 402)
        self.assertIs(type(fixture["expected"]["amount"]), int)
        encoded = fixture["headers"][0][1]
        raw_payload = base64.b64decode(encoded, validate=True)
        self.assertEqual(base64.b64encode(raw_payload).decode("ascii"), encoded)
        payload = json.loads(raw_payload.decode("utf-8"))
        self.assertEqual(payload["x402Version"], 2)
        acceptance = payload["accepts"][0]
        self.assertEqual(acceptance["network"], "eip155:example")
        self.assertEqual(acceptance["amount"], "1000")
        self.assertEqual(acceptance["maxTimeoutSeconds"], 60)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "valid.json"
            path.write_text(first.stdout, encoding="utf-8")
            result = run_cli("check", str(path), "--json")
            report = self.assertJsonReport(result, 0)
            self.assertTrue(report["valid"])
            self.assertEqual(report["acceptance_count"], 1)

    def test_check_invalid_expected_price_returns_one(self):
        _, fixture = self.sample()
        fixture["expected"]["amount"] = 999
        fixture["synthetic_secret"] = SECRET
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid-price.json"
            path.write_text(json.dumps(fixture, allow_nan=False), encoding="utf-8")
            result = run_cli("check", str(path), "--json")
            report = self.assertJsonReport(result, 1)
            self.assertFalse(report["valid"])
            self.assertIn(
                "expected_amount_mismatch",
                [issue["code"] for issue in report["issues"]],
            )
            self.assertIn(
                "/expected/amount",
                [issue["path"] for issue in report["issues"]],
            )
            output = result.stdout + result.stderr
            self.assertNotIn(SECRET, output)
            self.assertNotIn(str(path), output)
            self.assertNotIn(fixture["headers"][0][1], output)

    def test_duplicate_outer_json_returns_two(self):
        raw = (
            '{"status":402,"status":402,"headers":[],'
            '"secret":"' + SECRET + '"}'
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.json"
            path.write_bytes(raw)
            result = run_cli("check", str(path), "--json")
            self.assertInputError(
                result,
                "duplicate_json_key",
                SECRET,
                str(path),
                raw.decode("utf-8"),
            )

    def test_invalid_utf8_returns_two(self):
        raw = b'{"secret":"' + SECRET.encode("ascii") + b'"}\xff'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid-utf8.json"
            path.write_bytes(raw)
            result = run_cli("check", str(path), "--json")
            self.assertInputError(result, "invalid_utf8", SECRET, str(path))

    def test_too_large_file_returns_two(self):
        raw = b'{"secret":"' + SECRET.encode("ascii") + b'"}'
        raw += b" " * (64 * 1024 + 1 - len(raw))
        self.assertEqual(len(raw), 64 * 1024 + 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "too-large.json"
            path.write_bytes(raw)
            result = run_cli("check", str(path), "--json")
            self.assertInputError(result, "input_too_large", SECRET, str(path))

    def test_nonregular_file_returns_two(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / SECRET
            path.mkdir()
            result = run_cli("check", str(path), "--json")
            self.assertInputError(result, "input_error", SECRET, str(path))

    def test_symlink_file_returns_two(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "target.json"
            target.write_text("{}", encoding="utf-8")
            link = Path(directory) / (SECRET + ".json")
            try:
                os.symlink(str(target), str(link))
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are unavailable")
            result = run_cli("check", str(link), "--json")
            self.assertInputError(
                result,
                "input_error",
                SECRET,
                str(link),
                str(target),
            )

    def test_help_succeeds(self):
        for args in (
            ("--help",),
            ("demo", "--help"),
            ("sample", "--help"),
            ("check", "--help"),
        ):
            with self.subTest(args=args):
                result = run_cli(*args)
                self.assertEqual(
                    result.returncode,
                    0,
                    msg="stdout={!r} stderr={!r}".format(result.stdout, result.stderr),
                )
                self.assertIn("usage:", result.stdout)


if __name__ == "__main__":
    unittest.main()
