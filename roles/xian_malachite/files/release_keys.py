"""SLH-DSA-SHA2-192s adapter for TUF canonical JSON metadata."""

import hashlib
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from securesystemslib.exceptions import UnverifiedSignatureError
from securesystemslib.formats import encode_canonical
from securesystemslib.signer import KEY_FOR_TYPE_AND_SCHEME, SSlibKey

ALGORITHM = "SLH-DSA-SHA2-192s"
# DER SubjectPublicKeyInfo header for id-slh-dsa-sha2-192s and a 48-byte key.
SPKI = bytes.fromhex("3040300b0609608648016503040316033100")
SIGNATURE_BYTES = 16224


def openssl(*args, check=True):
    return subprocess.run(
        ["openssl", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=check,
    )


def public_key(key):
    mode = key.lstat().st_mode
    if not stat.S_ISREG(mode) or mode & 0o077:
        raise ValueError("use a private regular key file with mode 0600")
    encoded = openssl("pkey", "-in", key, "-pubout", "-outform", "DER").stdout
    if not encoded.startswith(SPKI) or len(encoded) != len(SPKI) + 48:
        raise ValueError(f"expected {ALGORITHM}")
    return encoded[len(SPKI) :].hex()


def keygen(key):
    secret = openssl("genpkey", "-algorithm", ALGORITHM).stdout
    with os.fdopen(
        os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
    ) as file:
        file.write(secret)
        file.flush()
        os.fsync(file.fileno())
    print(public_key(key))


TYPE = "xian-slh-dsa"
SCHEME = "slh-dsa-sha2-192s"


def key_for(pin):
    if not isinstance(pin, str) or not re.fullmatch("[0-9a-f]{96}", pin):
        raise ValueError("invalid SLH-DSA public key")
    descriptor = dict(keytype=TYPE, scheme=SCHEME, keyval={"public": pin})
    keyid = hashlib.sha256(encode_canonical(descriptor).encode()).hexdigest()
    return SlhKey(keyid, TYPE, SCHEME, descriptor["keyval"])


class SlhKey(SSlibKey):
    @classmethod
    def from_dict(cls, keyid, key_dict):
        key = key_for(key_dict["keyval"]["public"])
        if keyid != key.keyid or key_dict != key.to_dict():
            raise ValueError("noncanonical release key")
        return key

    def verify_signature(self, signature, data):
        if signature.keyid != self.keyid or not re.fullmatch(
            f"[0-9a-f]{{{SIGNATURE_BYTES * 2}}}", signature.signature
        ):
            raise UnverifiedSignatureError("invalid SLH-DSA signature encoding")
        with tempfile.TemporaryDirectory() as work:
            public = Path(work) / "key.der"
            public.write_bytes(SPKI + bytes.fromhex(self.keyval["public"]))
            sig = Path(work) / "sig"
            sig.write_bytes(bytes.fromhex(signature.signature))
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


KEY_FOR_TYPE_AND_SCHEME[TYPE, SCHEME] = SlhKey


def sign(key, data, outbox):
    public = key_for(public_key(key))
    with tempfile.TemporaryDirectory() as work:
        payload = Path(work) / "payload"
        payload.write_bytes(data)
        signature = openssl(
            "pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", payload
        ).stdout
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError("unexpected signature length")
    output = outbox / f"{public.keyid}.sig"
    with output.open("xb") as file:
        file.write(signature)
    print(output)
