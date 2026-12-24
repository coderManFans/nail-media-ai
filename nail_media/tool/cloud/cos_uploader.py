"""COS 批量上传器（凭证只从环境变量读取，不落盘、不进日志）。

规则见 sdd/changes/active/CHG-20261221-001-cos-upload。
COS 客户端通过依赖注入传入，测试用 fake client，不依赖真实凭证。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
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

    def list_keys(self, prefix: str) -> list[str]: ...

    def delete_object(self, key: str) -> None: ...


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


@dataclass
class DeleteConfig:
    """删除策略：dry-run / 显式授权 / 重试 / 目标前缀白名单 / 数量上限。

    authorized 是工具层闸门：真实删除必须为真，dry-run 不要求。
    prefix_whitelist 防止误删桶内非 nails/ 对象。
    """
    dry_run: bool = False
    authorized: bool = False
    max_retries: int = 2
    retry_interval: float = 0.5
    prefix_whitelist: str = "nails/"
    limit: int = 0  # 0 表示不限制


@dataclass
class DeleteResult:
    deleted: int = 0
    skipped: int = 0
    would_delete: int = 0
    rejected: list[dict] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)


def diff_orphan_keys(remote_keys: Iterable[str], manifest_keys: Iterable[str]) -> list[str]:
    """返回云端存在但合格清单中不存在的 key（孤儿），保持稳定顺序与去重。"""
    keep = set(manifest_keys)
    seen: set[str] = set()
    orphans: list[str] = []
    for key in remote_keys:
        if key not in keep and key not in seen:
            orphans.append(key)
            seen.add(key)
    return orphans


def delete_keys(
    keys: Iterable[str],
    client: CosClientProtocol,
    config: DeleteConfig,
) -> DeleteResult:
    """按白名单前缀受控删除。

    - 真实删除要求 config.authorized=True，否则拒绝（DEL-BR-001）。
    - 不在 prefix_whitelist 内的 key 记入 rejected，不调用删除接口（DEL-BR-002）。
    - dry-run 只统计 would_delete，不联网、不删除（DEL-BR-003）。
    - 删除失败按 max_retries 有限重试，超限记 failed 并继续（DEL-BR-003）。
    - limit>0 时只处理前 limit 个通过白名单的 key。
    - 结果不含任何凭证字段（DEL-BR-002）。
    """
    if not config.dry_run and not config.authorized:
        raise PermissionError("真实删除需显式授权（authorized=True）")

    result = DeleteResult()
    processed = 0
    for key in keys:
        if not key.startswith(config.prefix_whitelist):
            result.rejected.append({"key": key, "reason": f"不在白名单前缀 {config.prefix_whitelist!r} 内"})
            continue

        if config.dry_run:
            if config.limit and processed >= config.limit:
                result.skipped += 1
                continue
            result.would_delete += 1
            processed += 1
            continue

        if config.limit and processed >= config.limit:
            result.skipped += 1
            continue

        last_error: Exception | None = None
        for attempt in range(config.max_retries + 1):
            try:
                client.delete_object(key)
                last_error = None
                break
            except Exception as exc:  # noqa: BLE001 - 网络异常统一按重试策略处理
                last_error = exc
                if attempt < config.max_retries and config.retry_interval > 0:
                    time.sleep(config.retry_interval)

        if last_error is not None:
            result.failed.append({"key": key, "error": str(last_error)})
        else:
            result.deleted += 1
        processed += 1

    return result


def load_credentials_from_dotenv(path: Path | None = None) -> None:
    """进程启动时从 ~/.cos_env 补载缺失的 COS 环境变量（不覆盖已有值）。

    仅填充尚未设置的变量，避免不同启动入口漏 source 导致凭证缺失；
    密钥仍不落盘到项目、不进日志、不进仓库。
    """
    env_file = path or (Path.home() / ".cos_env")
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in REQUIRED_ENV or os.environ.get(key):
            continue
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ[key] = value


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


def map_put_headers(headers: dict | None) -> dict[str, Any]:
    """把通用 headers 映射为 COS SDK put_object 的合法具名参数。

    SDK 不接受名为 "Header" 的参数；Content-Type 对应 ContentType，
    x-cos-meta-* 自定义元数据以同名具名参数传入。未知 header 忽略，避免误传。
    """
    out: dict[str, Any] = {}
    for name, value in (headers or {}).items():
        low = str(name).lower()
        if low == "content-type":
            out["ContentType"] = value
        elif low.startswith("x-cos-meta-"):
            out[low] = value
    return out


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
                put_kwargs.update(map_put_headers(headers))
                resp = raw.put_object(**put_kwargs)
            return {
                "fileID": f"cloud://{credentials.bucket}/{key}",
                "url": f"https://{credentials.bucket}.cos.{credentials.region}.myqcloud.com/{key}",
                "etag": resp.get("ETag"),
            }

        def list_keys(self, prefix: str) -> list[str]:
            """分页列举给定前缀下的所有对象 Key。"""
            keys: list[str] = []
            marker = ""
            while True:
                kwargs: dict[str, Any] = {
                    "Bucket": credentials.bucket,
                    "Prefix": prefix,
                }
                if marker:
                    kwargs["Marker"] = marker
                resp = raw.list_objects(**kwargs)
                contents = resp.get("Contents", []) or []
                for item in contents:
                    key = item.get("Key")
                    if key:
                        keys.append(key)
                if str(resp.get("IsTruncated", "false")).lower() == "true":
                    marker = resp.get("NextMarker") or (keys[-1] if keys else "")
                    if not marker:
                        break
                else:
                    break
            return keys

        def delete_object(self, key: str) -> None:
            raw.delete_object(Bucket=credentials.bucket, Key=key)

    return _Client()
