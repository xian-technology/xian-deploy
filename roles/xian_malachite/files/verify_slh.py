"""One-shot SLH-DSA verification using CPython's built-in SHA-2 implementations."""

import sys


def load_verifier(package_root):
    # This process is disposable. Never change imports in the signer or TUF
    # process. Block OpenSSL before importing hashlib, hmac or the SLH library.
    if not (sys.flags.isolated and sys.flags.no_site):
        raise RuntimeError("expected isolated interpreter without site initialization")
    if any(name in sys.modules for name in ("hashlib", "_hashlib", "_ssl")):
        raise RuntimeError("unexpected crypto module at startup")
    sys.modules["_hashlib"] = sys.modules["_ssl"] = None
    import hashlib

    providers = hashlib.sha256.__module__, hashlib.sha512.__module__
    if providers not in {("_sha2", "_sha2"), ("_sha256", "_sha512")}:
        raise RuntimeError("CPython built-in SHA-2 required")

    # -S skips site-packages. Restore only the pinned wheel's installation
    # directory, after standard-library modules, without running .pth files.
    sys.path.append(package_root)
    import slhdsa
    from slhdsa.lowlevel import parameters

    if (
        parameters.sha256 is not hashlib.sha256
        or parameters.sha512 is not hashlib.sha512
    ):
        raise RuntimeError("unexpected SLH-DSA hash provider")
    return slhdsa


def main():
    _, package_root, public_hex, signature_size = sys.argv
    slhdsa = load_verifier(package_root)
    public = slhdsa.PublicKey.from_digest(bytes.fromhex(public_hex), slhdsa.sha2_192s)
    signature = sys.stdin.buffer.read(int(signature_size))
    message = sys.stdin.buffer.read()
    if public.verify_pure(message, signature, ctx=b"") is not True:
        raise SystemExit(1)
    print("verified")


if __name__ == "__main__":
    main()
