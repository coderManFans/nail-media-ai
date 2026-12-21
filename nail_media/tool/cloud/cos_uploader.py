"""COS 批量上传器（凭证只从环境变量读取，不落盘、不进日志）。

规则见 sdd/changes/active/CHG-20261221-001-cos-upload。
COS 客户端通过依赖注入传入，测试用 fake client，不依赖真实凭证。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol


REQUIRED_ENV = (
    "COS_SECRET_ID",
    "COS_SECRET_KEY",
    "COS_BUCKET",
    "COS_REGION",
)


class CosClientProtocol(Protocol):
    def object_exists(self, key: str) -> bool: ...

    def put_object(self, key: str, local_path: str, headers: dict) -> dict: ...


@dataclass
class Credentials:
    secret_id: str
    secret_key: str
    bucket: str
    region: str

    def __repr__(self) -> str:  # 密钥不进日志
        return f"Credentials(bucket={self.bucket!r}, region={self.region!r}, secret_id=***)"


@dataclass
class UploaderConfig:
    dry_run: bool = False
    skip_existing: bool = True
    max_retries: int = 2
    retry_interval: float = 0.5
    fileid_meta: str | None = None
    limit: int | None = None


@dataclass
class UploadResult:
    uploaded: int = 0
    skipped: int = 0
    would_upload: int = 0
    failed: list[dict] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)


def load_credentials_from_env() -> Credentials:
    missing = [k for k in REQUIRED_ENV if not os.environ.get(k)]
    if missing:
        raise ValueError(
            "缺少 COS 凭证环境变量: " + ", ".join(missing)
        )
    return Credentials(
        secret_id=os.environ["COS_SECRET_ID"],
        secret_key=os.environ["COS_SECRET_KEY"],
        bucket=os.environ["COS_BUCKET"],
        region=os.environ["COS_REGION"],
    )


def upload_manifest(
    rows: Iterable[dict],
    client: CosClientProtocol,
    config: UploaderConfig,
) -> UploadResult:
    """按 manifest 逐条上传。

    - dry-run: 只统计，不调用 client
    - skip_existing: HEAD 已存在则跳过
    - 失败按 max_retries 有限重试，超限记入 failed 并继续
    - 成功后把 fileID/url 写入该行 uploaded 字段
    """
    result = UploadResult()

    for row in rows:
        item = dict(row)
        key = item["cloud_key"]
        local_path = item.get("local_path", "")

        if config.dry_run:
            result.would_upload += 1
            result.rows.append(item)
            continue

        if config.skip_existing and client.object_exists(key):
            result.skipped += 1
            result.rows.append(item)
            continue

        headers: dict[str, str] = {}
        if config.fileid_meta:
            headers["x-cos-meta-fileid"] = config.fileid_meta

        last_error: Exception | None = None
        response: dict | None = None
        for attempt in range(config.max_retries + 1):
            try:
                response = client.put_object(key, local_path, headers)
                last_error = None
                break
            except Exception as exc:  # noqa: BLE001 - 网络异常统一按重试策略处理
                last_error = exc
                if attempt < config.max_retries and config.retry_interval > 0:
                    time.sleep(config.retry_interval)

        if last_error is not None or response is None:
            result.failed.append(
                {
                    "sha256": item.get("sha256"),
                    "cloud_key": key,
                    "error": str(last_error) if last_error else "unknown",
                }
            )
            result.rows.append(item)
            continue

        item["uploaded"] = {
            "fileID": response.get("fileID"),
            "url": response.get("url"),
        }
        result.uploaded += 1
        result.rows.append(item)

    return result


def make_cos_client(credentials: Credentials) -> Any:
    """构造真实 COS 客户端。延迟导入，未安装依赖时给出明确提示。"""
    try:
        from qcloud_cos import CosConfig, CosS3Client
    except ImportError as exc:  # pragma: no cover - 依赖未安装时触发
        raise RuntimeError(
            "缺少 cos-python-sdk-v5，请先安装: pip install cos-python-sdk-v5"
        ) from exc

    config = CosConfig(
        Region=credentials.region,
        SecretId=credentials.secret_id,
        SecretKey=credentials.secret_key,
        Token=None,
        Scheme="https",
    )
    raw = CosS3Client(config)

    class _Client:
        def object_exists(self, key: str) -> bool:
            try:
                raw.head_object(Bucket=credentials.bucket, Key=key)
                return True
            except Exception:  # noqa: BLE001 - 404 等一律视为不存在
                return False

        def put_object(self, key: str, local_path: str, headers: dict) -> dict:
            with open(local_path, "rb") as fh:
                put_kwargs: dict[str, Any] = {
                    "Bucket": credentials.bucket,
                    "Key": key,
                    "Body": fh,
                }
                if headers:
                    put_kwargs["Header"] = headers
                resp = raw.put_object(**put_kwargs)
            return {
                "fileID": f"cloud://{credentials.bucket}/{key}",
                "url": f"https://{credentials.bucket}.cos.{credentials.region}.myqcloud.com/{key}",
                "etag": resp.get("ETag"),
            }

    return _Client()
