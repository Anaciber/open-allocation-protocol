# Copyright 2026 The Open Allocation Protocol Authors
# SPDX-License-Identifier: Apache-2.0
"""HTTP message signatures (RFC 9421) for evidence responses.

The signature says who answered. It is put on the HTTP response; the records
themselves carry no cryptography. Algorithm and encoding are the ones USP and
UCP already use for requests: ECDSA P-256 with SHA-256, raw r||s.

Needs the 'cryptography' package. The arbiter runs without it, unsigned.
"""
from __future__ import annotations

import base64
import hashlib
import time

COVERED = '("@status" "content-digest" "content-type" "@path";req)'


def _b64(data):
    return base64.b64encode(data).decode()


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def content_digest(raw):
    return "sha-256=:" + _b64(hashlib.sha256(raw).digest()) + ":"


def signature_base(status, digest, ctype, path, params):
    """RFC 9421, Section 2.5, for the four covered components."""
    return (f'"@status": {status}\n"content-digest": {digest}\n"content-type": {ctype}\n'
            f'"@path";req: {path}\n"@signature-params": {params}').encode()


class Signer:
    def __init__(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        self._key = ec.generate_private_key(ec.SECP256R1())
        numbers = self._key.public_key().public_numbers()
        x, y = (n.to_bytes(32, "big") for n in (numbers.x, numbers.y))
        self.keyid = "oap-" + _b64url(hashlib.sha256(x + y).digest())[:12]
        self.jwk = {"kty": "EC", "crv": "P-256", "alg": "ES256", "use": "sig",
                    "kid": self.keyid, "x": _b64url(x), "y": _b64url(y)}

    def sign_response(self, status, ctype, raw, path):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        digest = content_digest(raw)
        params = f'{COVERED};created={int(time.time())};keyid="{self.keyid}";alg="ecdsa-p256-sha256"'
        der = self._key.sign(signature_base(status, digest, ctype, path, params), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return {"Content-Digest": digest, "Signature-Input": "oap=" + params,
                "Signature": "oap=:" + _b64(raw_sig) + ":"}


def verify_response(jwks, status, headers, raw, path):
    """True if the response carries a valid signature by one of `jwks`. Raises on a bad one."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    sig_input, sig = headers.get("Signature-Input"), headers.get("Signature")
    if not sig_input or not sig:
        return False
    label, params = sig_input.split("=", 1)
    if not params.startswith(COVERED):
        raise ValueError("the signature does not cover the required components")
    if headers.get("Content-Digest") != content_digest(raw):
        raise ValueError("Content-Digest does not match the body")
    keyid = params.split('keyid="', 1)[1].split('"', 1)[0]
    jwk = next((k for k in jwks if k.get("kid") == keyid), None)
    if not jwk:
        raise ValueError(f"unknown key {keyid}")
    pad = lambda v: base64.urlsafe_b64decode(v + "=" * (-len(v) % 4))
    public = ec.EllipticCurvePublicNumbers(int.from_bytes(pad(jwk["x"]), "big"),
                                           int.from_bytes(pad(jwk["y"]), "big"),
                                           ec.SECP256R1()).public_key()
    raw_sig = base64.b64decode(sig.split("=:", 1)[1].rstrip(":"))
    der = encode_dss_signature(int.from_bytes(raw_sig[:32], "big"), int.from_bytes(raw_sig[32:], "big"))
    base = signature_base(status, headers["Content-Digest"], headers.get("Content-Type"), path, params)
    public.verify(der, base, ec.ECDSA(hashes.SHA256()))  # raises InvalidSignature
    return True
