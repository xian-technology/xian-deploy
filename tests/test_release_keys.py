"""Regression tests for the Xian TUF profile using disposable offline keys."""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

FILES = Path(__file__).absolute().parents[1] / "roles/xian_malachite/files"
with patch.object(sys, "path", [str(FILES), *sys.path]):
    import release_keys as keys
    import release_metadata as profile
    from securesystemslib.exceptions import UnverifiedSignatureError
    from tuf.api.metadata import Metadata, Signature, TargetFile, Targets


class NistVectorTest(unittest.TestCase):
    def test_verifier_uses_isolated_builtin_sha2_on_public_inputs(self):
        fixture = FILES.parents[2] / "tests/fixtures/slh-dsa-sha2-192s-282.json"
        vector = json.loads(fixture.read_bytes())
        public, message, signature = (
            bytes.fromhex(vector[k]) for k in ("pk", "message", "signature")
        )
        with patch.object(keys.subprocess, "run", wraps=subprocess.run) as invoke:
            keys.verify_independently(public, message, signature)
        self.assertEqual(invoke.call_count, 1)
        call = invoke.call_args
        self.assertEqual(call.args[0][:2], [sys.executable, "-IS"])
        self.assertEqual(call.kwargs["input"], signature + message)
        self.assertEqual(call.kwargs["env"], {})
        with patch.object(keys.subprocess, "run") as worker:
            with self.assertRaises(UnverifiedSignatureError):
                keys.verify_independently(public, message, signature[:-1])
            with self.assertRaises(UnverifiedSignatureError):
                keys.verify_independently(public[:-1], message, signature)
            worker.assert_not_called()

    def test_missing_package_and_worker_timeout_fail_closed(self):
        inputs = (bytes(48), b"message", bytes(keys.SIGNATURE_BYTES))
        for spec in (None, SimpleNamespace(origin=None)):
            with (
                patch.object(keys.importlib.util, "find_spec", return_value=spec),
                self.assertRaises(UnverifiedSignatureError),
            ):
                keys.verify_independently(*inputs)
        with (
            patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired([], 15)
            ),
            self.assertRaises(UnverifiedSignatureError),
        ):
            keys.verify_independently(*inputs)

    def test_worker_refuses_preloaded_hashlib(self):
        result = subprocess.run(
            [
                sys.executable,
                "-IS",
                "-c",
                (
                    "import hashlib, runpy, sys; "
                    "runpy.run_path(sys.argv[1])['load_verifier']('')"
                ),
                keys.WORKER,
            ],
            env={},
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"unexpected crypto module at startup", result.stderr)

    def test_acvp_fips205_external_pure_empty_context(self):
        # NIST ACVP sigVer group 21, passing case 282. No private material.
        fixture = FILES.parents[2] / "tests/fixtures/slh-dsa-sha2-192s-282.json"
        vector = json.loads(fixture.read_bytes())
        self.assertEqual(vector["parameterSet"], keys.ALGORITHM)
        self.assertEqual(vector["context"], "")
        key = keys.key_for(vector["pk"].lower())
        message = bytes.fromhex(vector["message"])
        sig = Signature(key.keyid, vector["signature"].lower())
        key.verify_signature(sig, message)
        # Neither verifier can authorize a signature on its own.
        with (
            patch.object(keys, "openssl", return_value=SimpleNamespace(returncode=1)),
            self.assertRaises(UnverifiedSignatureError),
        ):
            key.verify_signature(sig, message)
        with (
            patch.object(keys, "openssl", return_value=SimpleNamespace(returncode=0)),
            self.assertRaises(UnverifiedSignatureError),
        ):
            key.verify_signature(sig, message + b"!")
        with self.assertRaises(UnverifiedSignatureError):
            key.verify_signature(sig, message + b"!")
        with self.assertRaises(UnverifiedSignatureError):
            key.verify_signature(Signature("0" * 64, sig.signature), message)
        altered = bytearray.fromhex(sig.signature)
        altered[-1] ^= 1
        with self.assertRaises(UnverifiedSignatureError):
            key.verify_signature(Signature(key.keyid, altered.hex()), message)


class AdapterTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.key = self.home / "signer"
        with patch("builtins.print"):
            keys.keygen(self.key)
        self.public = keys.key_for(keys.public_key(keys.private_key(self.key)))

    def test_independent_verification_failure_never_exports(self):
        worker = self.home / "worker.py"
        for code in ("", "print('wrong')", "print('verified'); raise SystemExit(1)"):
            worker.write_text(code)
            with (
                self.subTest(code=code),
                patch.object(keys, "WORKER", worker),
                self.assertRaises(UnverifiedSignatureError),
            ):
                keys.sign(self.key, b"reviewed statement", self.home)
            self.assertEqual(list(self.home.glob("*.sig")), [])

    def test_bad_provider_result_never_leaves_signer(self):
        run = keys.openssl

        def faulty(*args, **kwargs):
            result = run(*args, **kwargs)
            if "-sign" in args:
                result.stdout = bytes(keys.SIGNATURE_BYTES)
            return result

        with (
            patch.object(keys, "openssl", faulty),
            self.assertRaises((ValueError, UnverifiedSignatureError)),
        ):
            keys.sign(self.key, b"reviewed statement", self.home)
        self.assertEqual(list(self.home.glob("*.sig")), [])

    def test_private_input_must_be_one_bounded_regular_key(self):
        link = self.home / "link"
        link.symlink_to(self.key)
        with self.assertRaises((ValueError, OSError)):
            keys.private_key(link)
        pem = self.key.read_bytes()
        for other in (pem + pem, pem + b"\n" * 8192):
            self.key.write_bytes(other)
            with self.assertRaises(ValueError):
                keys.public_key(keys.private_key(self.key))

    def test_signing_uses_the_same_checked_key_after_path_changes(self):
        run = keys.openssl

        def remove_after_derivation(*args, **kwargs):
            result = run(*args, **kwargs)
            if args[0] == "pkey":
                self.key.unlink()
            return result

        data = b"reviewed statement"
        with (
            patch.object(keys, "openssl", remove_after_derivation),
            patch("builtins.print"),
        ):
            keys.sign(self.key, data, self.home)
        raw = (self.home / f"{self.public.keyid}.sig").read_bytes()
        self.public.verify_signature(Signature(self.public.keyid, raw.hex()), data)

    def test_exact_input_limits_and_private_mode(self):
        size = self.key.stat().st_size
        self.key.chmod(0o644)
        with self.assertRaises(ValueError):
            keys.private_key(self.key)
        self.assertEqual(keys.read_regular(self.key, size), self.key.read_bytes())
        with self.assertRaises(ValueError):
            keys.read_regular(self.key, size - 1)

    def test_pin_and_descriptor_are_canonical(self):
        for value in (None, "AB" * 48, "bb", 1):
            with self.assertRaises(ValueError):
                keys.key_for(value)
        descriptor = self.public.to_dict()
        parse = keys.SlhKey.from_dict
        self.assertEqual(parse(self.public.keyid, descriptor), self.public)
        with self.assertRaises(ValueError):
            parse("0" * 64, descriptor)
        with self.assertRaises(ValueError):
            parse(self.public.keyid, dict(descriptor, extra=True))

    def test_rejects_wrong_algorithm_and_invalid_provider_input(self):
        bad = keys.openssl("genpkey", "-algorithm", "SLH-DSA-SHAKE-192s").stdout
        with self.assertRaises(ValueError):
            keys.public_key(bad)
        with self.assertRaises(subprocess.CalledProcessError):
            keys.openssl("pkey", "-noout", secret=b"invalid")

    def test_no_implicit_signature_coercion(self):
        for value in (None, 42, "ff", "AB" * keys.SIGNATURE_BYTES):
            with self.assertRaises(UnverifiedSignatureError):
                self.public.verify_signature(Signature(self.public.keyid, value), b"x")


class ApprovalTest(unittest.TestCase):
    def test_prepare_checks_even_keys_in_separate_delegation_branches(self):
        with tempfile.TemporaryDirectory() as work:
            policy = Path(work) / "policy.json"
            pins = [f"{i:096x}" for i in range(5)]
            policy.write_text(
                json.dumps({"releases-native": pins, "checkpoints-native": pins})
            )
            args = SimpleNamespace(
                policy=policy,
                role="releases-native",
                version=1,
                expires=2**31,
                manifest=None,
                checkpoint=None,
                out=Path(work) / "draft",
            )
            with self.assertRaisesRegex(ValueError, "distinct"):
                profile.prepare(args)
            self.assertFalse(args.out.exists())

    def test_publisher_bounds_signature_count_before_opening_files(self):
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            for i in range(profile.LIMIT // (keys.SIGNATURE_BYTES * 2) + 1):
                (directory / f"{i:064x}.sig").touch()
            with self.assertRaisesRegex(ValueError, "too many signatures"):
                profile.collect_signatures(directory, Metadata(Targets()))

    def test_offline_review_rejects_malformed_approvals_before_signing(self):
        artifact = TargetFile.from_data(profile.RELEASE, b"release", ["sha256"])
        targets = Targets(
            expires=datetime.now(UTC) + timedelta(days=1),
            targets={profile.RELEASE: artifact},
            unrecognized_fields={"xian_role": "releases"},
        )
        custom = {
            "image": "x@y",
            "sequence": 1,
            "expires": int(targets.expires.timestamp()),
        }
        artifact.unrecognized_fields["custom"] = dict(
            custom, image="node@sha256:" + "1" * 64
        )
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "draft"

            def review():
                path.write_bytes(Metadata(targets).to_bytes())
                return profile.draft(path)

            self.assertEqual(review().signed.targets[profile.RELEASE], artifact)
            for change in (
                custom,
                {"sequence": True},
                {"expires": 1},
                {"unknown": True},
            ):
                with (
                    self.subTest(change=change),
                    patch.dict(artifact.custom, change),
                    self.assertRaises(ValueError),
                ):
                    review()
            for digest in ("bad", "A" * 64):
                with (
                    patch.dict(artifact.hashes, sha256=digest),
                    self.assertRaises(ValueError),
                ):
                    review()
