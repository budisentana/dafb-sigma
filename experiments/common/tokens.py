"""Token sets for E6-E8 (same JWS compact format as the vendored jws_tokens).

Kinds (CLI `kind` argument):
  ES256, EdDSA, ML-DSA-44, ML-DSA-65, ML-DSA-87   vendored TokenSigner, unchanged
  HYB-65        hybrid: alg "ML-DSA-65+Ed25519", signature = ML-DSA-65 sig || Ed25519 sig (both must verify)
  SLH-128s      alg "SLH-DSA-SHA2-128s" (liboqs SLH_DSA_PURE_SHA2_128S)
  SLH-128f      alg "SLH-DSA-SHA2-128f" (liboqs SLH_DSA_PURE_SHA2_128F)
  SYN-<bytes>   synthetic size: Ed25519-signed token with a `pad` claim so the full token
                (incl. "Bearer ") is <bytes> long. Verification cost stays at Ed25519, so
                only the size varies.

A token set = one key pair + N tokens with distinct `sub`, stored as JSON in keys/tokensets/.
  python -m experiments.common.tokens ML-DSA-65 128
"""

import base64
import hashlib
import json
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments.common.util import KEYS_DIR, add_vendor_path

add_vendor_path()
from interceptors.jws_tokens import (BEARER_PREFIX, SCHEMES, TokenSigner, TokenVerifier,  # noqa: E402
                                     b64url, b64url_decode)

TOKENSET_DIR = KEYS_DIR / "tokensets"
EXP = 1830297600          # 2028-01-01, as JISA E4+
OQS_NAMES = {"SLH-DSA-SHA2-128s": "SLH_DSA_PURE_SHA2_128S", "SLH-DSA-SHA2-128f": "SLH_DSA_PURE_SHA2_128F"}
KIND_ALG = {"HYB-65": "ML-DSA-65+Ed25519", "SLH-128s": "SLH-DSA-SHA2-128s", "SLH-128f": "SLH-DSA-SHA2-128f"}
HYBRID = "ML-DSA-65+Ed25519"


CLAIM_SIZE = 200


def base_claims(i):
    """Exactly 200 bytes of compact JSON, same fields and sizes as the JISA claim set
    (dafb-grpc-interceptor e4_benchmark.claim_set / e7 channel_claims), distinct `sub` per i."""
    claims = {"sub": f"sigma_client_{i:06d}".ljust(25, "x"), "role": "research_experimenter",
              "iss": "dafb-e4", "aud": "dafb-grpc", "iat": 1767225600, "exp": EXP, "jti": ""}
    pad = CLAIM_SIZE - len(json.dumps(claims, separators=(",", ":")).encode())
    claims["jti"] = f"{i:0{pad}d}"[-pad:]
    assert len(json.dumps(claims, separators=(",", ":")).encode()) == CLAIM_SIZE
    return claims


class _ExtSigner:
    """Signer for algorithms the vendored code does not know (SLH-DSA, hybrid)."""

    def __init__(self, alg):
        import oqs
        self.alg = alg
        if alg == HYBRID:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ed25519
            self._pq = oqs.Signature("ML-DSA-65")
            pq_pub = self._pq.generate_keypair()
            self._ed = ed25519.Ed25519PrivateKey.generate()
            ed_pub = self._ed.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            self.public_key = pq_pub + ed_pub          # ed25519 key = last 32 bytes
            self.sign = lambda m: self._pq.sign(m) + self._ed.sign(m)
        else:
            self._pq = oqs.Signature(OQS_NAMES[alg])
            self.public_key = self._pq.generate_keypair()
            self.sign = self._pq.sign
        self.header_b64 = b64url(json.dumps({"alg": alg, "typ": "JWT"}, separators=(",", ":")).encode())

    def make_token(self, claims):
        claims_b64 = b64url(json.dumps(claims, separators=(",", ":")).encode())
        si = f"{self.header_b64}.{claims_b64}"
        return f"{BEARER_PREFIX}{si}.{b64url(self.sign(si.encode('ascii')))}"


class ExtVerifier:
    """token -> claims or None. Vendored TokenVerifier for its schemes, own code for SLH-DSA and hybrid."""

    def __init__(self, public_keys):
        std = {a: k for a, k in public_keys.items() if a in SCHEMES}
        self._std = TokenVerifier(std) if std else None
        self._ext = {}
        for alg, key in public_keys.items():
            if alg in SCHEMES:
                continue
            import oqs
            if alg == HYBRID:
                from cryptography.exceptions import InvalidSignature
                from cryptography.hazmat.primitives.asymmetric import ed25519
                pq, ed = oqs.Signature("ML-DSA-65"), ed25519.Ed25519PublicKey.from_public_bytes(key[-32:])
                pq_pub, pq_len = key[:-32], pq.details["length_signature"]

                def verify(m, s, pq=pq, ed=ed, pq_pub=pq_pub, pq_len=pq_len):
                    if len(s) != pq_len + 64 or not pq.verify(m, s[:pq_len], pq_pub):
                        return False
                    try:
                        ed.verify(s[pq_len:], m)
                        return True
                    except InvalidSignature:
                        return False
            else:
                sig = oqs.Signature(OQS_NAMES[alg])

                def verify(m, s, sig=sig, key=key):
                    return bool(sig.verify(m, s, key))
            self._ext[alg] = verify

    def __call__(self, token):
        if not token.startswith(BEARER_PREFIX):
            return None
        try:
            h_b64, c_b64, s_b64 = token[len(BEARER_PREFIX):].split(".")
            alg = json.loads(b64url_decode(h_b64)).get("alg")
        except Exception:
            return None
        if alg in self._ext:
            try:
                claims = json.loads(b64url_decode(c_b64))
                sig = b64url_decode(s_b64)
            except Exception:
                return None
            if not self._ext[alg](f"{h_b64}.{c_b64}".encode("ascii"), sig):
                return None
            exp = claims.get("exp")
            if isinstance(exp, (int, float)) and exp <= time.time():
                return None
            return claims
        return self._std(token) if self._std is not None else None


def _signer(kind):
    if kind in SCHEMES:
        return TokenSigner(kind), kind
    if kind.startswith("SYN-"):
        return TokenSigner("EdDSA"), "EdDSA"
    alg = KIND_ALG[kind]
    return _ExtSigner(alg), alg


def _padded(signer, claims, target):
    """Token of exactly `target` characters (EdDSA signature length is fixed)."""
    claims = dict(claims, pad="")
    base = len(signer.make_token(claims))
    need = target - base
    if need < 0:
        raise ValueError(f"synthetic size {target} below minimum {base}")
    # base64url: 4 chars per 3 bytes of JSON; adjust until exact
    for extra in range(0, 4):
        claims["pad"] = "x" * max(0, (need * 3) // 4 + extra)
        tok = signer.make_token(claims)
        if len(tok) >= target:
            break
    while len(tok) > target and claims["pad"]:
        claims["pad"] = claims["pad"][:-1]
        tok = signer.make_token(claims)
    return tok


def generate(kind, n):
    signer, alg = _signer(kind)
    target = int(kind[4:]) if kind.startswith("SYN-") else None
    t0 = time.perf_counter()
    toks = [(_padded(signer, base_claims(i), target) if target else signer.make_token(base_claims(i))) for i in range(n)]
    gen_s = time.perf_counter() - t0
    return {"kind": kind, "alg": alg, "n": n, "pubkeys": {alg: signer.public_key.hex()},
            "token_len": [min(map(len, toks)), max(map(len, toks))], "gen_seconds": round(gen_s, 3), "tokens": toks}


class Minter:
    """Fresh tokens on demand (E8 calls-per-token), for SYN-* (Ed25519) and ML-DSA-* kinds.

    Key material comes from a minter file written by `minter_file(kind)`; experimental keys only,
    kept in keys/ (git-ignored). Token i has the same size as every other token of the kind.
    """

    def __init__(self, path):
        d = json.loads(Path(path).read_text())
        self.kind, self.alg = d["kind"], d["alg"]
        sk = bytes.fromhex(d["secret_hex"])
        self.public_key = bytes.fromhex(d["public_hex"])
        if self.alg == "EdDSA":
            from cryptography.hazmat.primitives.asymmetric import ed25519
            key = ed25519.Ed25519PrivateKey.from_private_bytes(sk)
            sign = key.sign
        else:
            import oqs
            self._oqs = oqs.Signature(self.alg, secret_key=sk)
            sign = self._oqs.sign
        self.sign = sign
        self.header_b64 = b64url(json.dumps({"alg": self.alg, "typ": "JWT"}, separators=(",", ":")).encode())
        self.pad = d.get("pad_len")

    def mint(self, i):
        claims = base_claims(i % 10**6)
        claims["jti"] = f"{i:0{len(claims['jti'])}d}"[-len(claims["jti"]):]
        if self.pad is not None:
            claims["pad"] = "x" * self.pad
        claims_b64 = b64url(json.dumps(claims, separators=(",", ":")).encode())
        si = f"{self.header_b64}.{claims_b64}"
        return f"{BEARER_PREFIX}{si}.{b64url(self.sign(si.encode('ascii')))}"


def minter_file(kind):
    """Create (once) keys/tokensets/<kind>_minter.json and the matching 4-token verify set; returns both paths."""
    TOKENSET_DIR.mkdir(parents=True, exist_ok=True)
    p = TOKENSET_DIR / f"{kind}_minter.json"
    vs = TOKENSET_DIR / f"{kind}_minterpub.json"
    if p.exists() and vs.exists():
        return p, vs
    if kind.startswith("SYN-"):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519
        key = ed25519.Ed25519PrivateKey.generate()
        sk = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        pk = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        alg = "EdDSA"
    elif kind in ("ML-DSA-44", "ML-DSA-65", "ML-DSA-87"):
        import oqs
        s = oqs.Signature(kind)
        pk = s.generate_keypair()
        sk = s.export_secret_key()
        alg = kind
    else:
        raise ValueError(f"no minter for {kind} (use a pre-generated pool)")
    d = {"kind": kind, "alg": alg, "secret_hex": sk.hex(), "public_hex": pk.hex(), "pad_len": None}
    p.write_text(json.dumps(d))
    m = Minter(p)
    if kind.startswith("SYN-"):
        target = int(kind[4:])
        m.pad = 0
        base = len(m.mint(0))
        lo, hi = 0, max(0, target)
        while lo < hi:                       # largest pad with len <= target
            mid = (lo + hi + 1) // 2
            m.pad = mid
            if len(m.mint(0)) <= target:
                lo = mid
            else:
                hi = mid - 1
        if base > target:
            raise ValueError(f"synthetic size {target} below minimum {base}")
        d["pad_len"] = lo
        p.write_text(json.dumps(d))
        m = Minter(p)
    toks = [m.mint(i) for i in range(4)]
    vs.write_text(json.dumps({"kind": kind, "alg": alg, "n": 4, "pubkeys": {alg: pk.hex()},
                              "token_len": [len(toks[0]), len(toks[0])], "gen_seconds": 0, "tokens": toks,
                              "minter": str(p)}))
    return p, vs


def tokenset_path(kind, n):
    return TOKENSET_DIR / f"{kind}_{n}.json"


def ensure(kind, n):
    """Path of a cached token set with at least n tokens (generated if missing)."""
    TOKENSET_DIR.mkdir(parents=True, exist_ok=True)
    existing = sorted((q for q in TOKENSET_DIR.glob(f"{kind}_*.json") if q.stem.rsplit("_", 1)[1].isdigit()),
                      key=lambda q: int(q.stem.rsplit("_", 1)[1]))
    for p in existing:
        if int(p.stem.rsplit("_", 1)[1]) >= n:
            return p
    p = tokenset_path(kind, n)
    data = generate(kind, n)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.rename(p)
    return p


def load(path):
    data = json.loads(Path(path).read_text())
    data["pubkeys"] = {a: bytes.fromhex(k) for a, k in data["pubkeys"].items()}
    return data


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


if __name__ == "__main__":
    if sys.argv[1] == "--minter":
        mp_, vs_ = minter_file(sys.argv[2])
        d = load(vs_)
        m = Minter(mp_)
        assert ExtVerifier(d["pubkeys"])(m.mint(12345)) is not None, "minter self-check failed"
        print(json.dumps({"minter": str(mp_), "verifyset": str(vs_), "token_len": d["token_len"]}))
        sys.exit(0)
    kind, n = sys.argv[1], int(sys.argv[2])
    p = ensure(kind, n)
    d = load(p)
    v = ExtVerifier(d["pubkeys"])
    assert v(d["tokens"][0]) is not None, "self-check failed"
    tampered = d["tokens"][0][:-6] + ("AAAAAA" if not d["tokens"][0].endswith("AAAAAA") else "BBBBBB")
    assert v(tampered) is None, "tamper check failed"
    print(json.dumps({"path": str(p), "alg": d["alg"], "n": d["n"], "token_len": d["token_len"],
                      "gen_seconds": d["gen_seconds"]}))
