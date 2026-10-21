"""Where opted-in photos live. A local folder in dev, an S3-compatible bucket in prod (encrypted at rest)."""
import os
import re
from pathlib import Path
from typing import Protocol

KEY_RE = re.compile(r"^[0-9a-f]{32}\.jpg$")     # keys are random ids we generate; anything else is refused


class Storage(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...


def _check(key: str) -> str:
    if not KEY_RE.match(key):
        raise ValueError("invalid storage key")
    return key


class LocalStorage:
    """Files are written with owner-only permissions. Dev only: production uses S3Storage."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / _check(key)

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        tmp.replace(path)                              # atomic: a half-written photo never appears under its key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        return self._path(key).exists()


class S3Storage:
    """Any S3-compatible service. Objects are encrypted server-side (SSE-KMS when a key id is set, otherwise AES-256).
    Also turn on default bucket encryption and block public access on the bucket itself."""

    def __init__(self, bucket: str, client=None, endpoint_url: str | None = None, region: str | None = None, kms_key_id: str | None = None):
        if client is None:
            import boto3
            client = boto3.client("s3", endpoint_url=endpoint_url, region_name=region)
        self.bucket, self.client, self.kms_key_id = bucket, client, kms_key_id

    def put(self, key: str, data: bytes) -> None:
        extra = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": self.kms_key_id} if self.kms_key_id else {"ServerSideEncryption": "AES256"}
        self.client.put_object(Bucket=self.bucket, Key=f"contributions/{_check(key)}", Body=data, ContentType="image/jpeg", **extra)

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=f"contributions/{_check(key)}")["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=f"contributions/{_check(key)}")

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=f"contributions/{_check(key)}")
            return True
        except Exception as e:  # botocore ClientError 404; avoid importing botocore for the type
            if getattr(e, "response", {}).get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise


def make_storage(backend: str, root: Path, bucket: str | None, endpoint_url: str | None, region: str | None, kms_key_id: str | None) -> Storage:
    if backend == "s3":
        if not bucket:
            raise RuntimeError("STORAGE_BACKEND=s3 needs S3_BUCKET")
        return S3Storage(bucket, endpoint_url=endpoint_url, region=region, kms_key_id=kms_key_id)
    return LocalStorage(root)
