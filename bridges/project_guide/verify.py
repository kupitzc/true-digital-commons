"""Offline receiver for two HZM guide files. Only identifiers and digests go to stdout."""
import base64
import hashlib
import json
import re
import sys

CAPABILITY = "project-guide-verify-v1"
ROLES = {"description", "usage"}


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def decode(value, limit):
    if not isinstance(value, str) or len(value) > 4 * ((limit + 2) // 3):
        raise ValueError("size")
    raw = base64.b64decode(value, validate=True)
    if not 0 < len(raw) <= limit or base64.b64encode(raw).decode() != value:
        raise ValueError("encoding")
    return raw


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def verify(inputs):
    if set(inputs) != {"anchor", "manifest_b64", "documents_b64"}:
        raise ValueError("inputs")
    anchor, documents = inputs["anchor"], inputs["documents_b64"]
    if set(anchor) != {"project_id", "revision", "manifest_sha256"} or set(documents) != ROLES:
        raise ValueError("fields")
    project = anchor["project_id"]
    if (not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", project) or ".." in project
            or project.endswith(".") or re.fullmatch(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?", project)):
        raise ValueError("project")
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", anchor["revision"]):
        raise ValueError("revision")
    raw_manifest = decode(inputs["manifest_b64"], 16 * 1024)
    if digest(raw_manifest) != anchor["manifest_sha256"]:
        raise ValueError("manifest digest")
    manifest = json.loads(raw_manifest.decode("utf-8"), object_pairs_hook=unique)
    hashes = {}
    for role in sorted(ROLES):
        raw = decode(documents[role], 128 * 1024)
        text = raw.decode("utf-8-sig")
        if not text.strip() or any(ord(c) < 32 and c not in "\t\r\n" for c in text):
            raise ValueError("document")
        hashes[role] = digest(raw)
    if manifest != {"schema": "harmonizer.project_guide.v1", "project_id": project, "sha256": hashes}:
        raise ValueError("content mismatch")
    return {"verified": {**anchor, "sha256": hashes}}


def main():
    try:
        limit = 400_000
        message = sys.stdin.buffer.read(limit + 1)
        if len(message) > limit:
            raise ValueError("request too large")
        req = json.loads(message.decode("utf-8"), object_pairs_hook=unique)
        if (req["schema_version"] != "tdc.invoke.v1" or req["capability_id"] != CAPABILITY
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", req["request_id"])):
            raise ValueError("envelope")
        outputs = verify(req["inputs"])
        # The restricted output vocabulary is entirely ASCII strings and object keys.
        canonical = json.dumps(outputs, sort_keys=True, separators=(",", ":")).encode("ascii")
        print(json.dumps({"schema_version": "tdc.receipt.v1", "request_id": req["request_id"],
                          "capability_id": CAPABILITY, "status": "OK", "outputs": outputs,
                          "artifacts": [], "runtime": {"ecosystem": "python", "backend": "stdlib",
                          "version": "1", "canonicalization": "rfc8785-jcs"},
                          "output_sha256": digest(canonical)}))
    except (ValueError, TypeError, KeyError, RecursionError):
        sys.exit("Guide verification failed.")


if __name__ == "__main__":
    main()
