"""SLH-DSA-SHA2-192s adapter for TUF canonical JSON metadata."""

import hashlib
import importlib.util
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from securesystemslib.exceptions import UnverifiedSignatureError
from securesystemslib.formats import encode_canonical
from securesystemslib.signer import KEY_FOR_TYPE_AND_SCHEME, Signature, SSlibKey

ALGORITHM = "SLH-DSA-SHA2-192s"
# DER SubjectPublicKeyInfo header for id-slh-dsa-sha2-192s and a 48-byte key.
SPKI = bytes.fromhex("3040300b0609608648016503040316033100")
SIGNATURE_BYTES = 16224
WORKER = Path(__file__).resolve().with_name("verify_slh.py")


def openssl(*args, check=True, secret=None):
    return subprocess.run(
        ["openssl", *args],
        input=secret,
        stdin=subprocess.DEVNULL if secret is None else None,
        timeout=60,
        capture_output=True,
        check=check,
    )


def read_regular(path, maximum, *, private=False):
    # Check the object we actually read. Opening a FIFO must not block.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            raise ValueError(f"expected regular file {path.name}")
        if private and mode & 0o077:
            raise ValueError("use a private regular key file with mode 0600")
        raw = source.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("file exceeds size limit")
    return raw


def private_key(path):
    return read_regular(path, 4096, private=True)


def public_key(secret):
    if not re.fullmatch(
        rb"-----BEGIN PRIVATE KEY-----\r?\n[A-Za-z0-9+/=\r\n]+-----END PRIVATE KEY-----\s*",
        secret,
    ):
        raise ValueError(f"expected one unencrypted {ALGORITHM} PKCS#8 key")
    encoded = openssl("pkey", "-pubout", "-outform", "DER", secret=secret).stdout
    if not encoded.startswith(SPKI) or len(encoded) != len(SPKI) + 48:
        raise ValueError(f"expected {ALGORITHM}")
    return encoded[len(SPKI) :].hex()


def keygen(key):
    secret = openssl("genpkey", "-algorithm", ALGORITHM).stdout
    pin = public_key(secret)
    with os.fdopen(
        os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
    ) as file:
        file.write(secret)
        file.flush()
        os.fsync(file.fileno())
    print(pin)


TYPE = "xian-slh-dsa"
SCHEME = "slh-dsa-sha2-192s"


def key_for(pin):
    if not isinstance(pin, str) or not re.fullmatch("[0-9a-f]{96}", pin):
        raise ValueError("invalid SLH-DSA public key")
    descriptor = {"keytype": TYPE, "scheme": SCHEME, "keyval": {"public": pin}}
    keyid = hashlib.sha256(encode_canonical(descriptor).encode()).hexdigest()
    return SlhKey(keyid, TYPE, SCHEME, descriptor["keyval"])


def verify_independently(public, data, signature):
    # Launch a fresh interpreter with no site hooks, inherited environment
    # or secret key material. Do not import the second provider here.
    if len(public) != 48 or len(signature) != SIGNATURE_BYTES:
        raise UnverifiedSignatureError("invalid SLH-DSA input size")
    spec = importlib.util.find_spec("slhdsa")
    if not spec or not spec.origin:
        raise UnverifiedSignatureError("install the pinned SLH-DSA verifier")
    package_root = Path(spec.origin).resolve().parents[1]
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-IS",
                WORKER,
                package_root,
                public.hex(),
                str(SIGNATURE_BYTES),
            ],
            input=signature + data,
            env={},
            capture_output=True,
            timeout=15,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise UnverifiedSignatureError(
            "independent SLH-DSA verifier unavailable"
        ) from error
    if result.stdout != b"verified\n":
        raise UnverifiedSignatureError("independent SLH-DSA verification failed")


class SlhKey(SSlibKey):
    @classmethod
    def from_dict(cls, keyid, key_dict):
        key = key_for(key_dict["keyval"]["public"])
        if keyid != key.keyid or key_dict != key.to_dict():
            raise ValueError("noncanonical release key")
        return key

    def verify_signature(self, signature, data):
        if (
            signature.keyid != self.keyid
            or not isinstance(signature.signature, str)
            or not re.fullmatch(
                f"[0-9a-f]{{{SIGNATURE_BYTES * 2}}}", signature.signature
            )
        ):
            raise UnverifiedSignatureError("invalid SLH-DSA signature encoding")
        raw_key = bytes.fromhex(self.keyval["public"])
        raw_sig = bytes.fromhex(signature.signature)
        with tempfile.TemporaryDirectory() as work:
            public = Path(work) / "key.der"
            public.write_bytes(SPKI + raw_key)
            sig = Path(work) / "sig"
            sig.write_bytes(raw_sig)
            payload = Path(work) / "payload"
            payload.write_bytes(data)
            result = openssl(
                "pkeyutl",
                "-verify",
                "-rawin",
                "-pubin",
                "-keyform",
                "DER",
                "-inkey",
                public,
                "-sigfile",
                sig,
                "-in",
                payload,
                check=False,
            )
            if result.returncode:
                raise UnverifiedSignatureError("SLH-DSA verification failed")
        verify_independently(raw_key, data, raw_sig)


KEY_FOR_TYPE_AND_SCHEME[TYPE, SCHEME] = SlhKey


def sign(key, data, outbox):
    secret = private_key(key)
    public = key_for(public_key(secret))
    with tempfile.TemporaryDirectory() as work:
        payload = Path(work) / "payload"
        payload.write_bytes(data)
        signature = openssl(
            "pkeyutl",
            "-sign",
            "-rawin",
            "-inkey",
            "/dev/stdin",
            "-in",
            payload,
            secret=secret,
        ).stdout
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError("unexpected signature length")
    # Never export a faulty signature, including one made with an
    # inconsistent private/public key pair.
    public.verify_signature(Signature(public.keyid, signature.hex()), data)
    output = outbox / f"{public.keyid}.sig"
    with output.open("xb") as file:
        file.write(signature)
    print(output)
