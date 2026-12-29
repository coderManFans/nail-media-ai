"""感知哈希与近重复分组（图像处理工具，独立于任何 Agent Skill 生命周期）。

用途：在构建评测集时按“近重复组”划分开发/锁定集，避免同一张图（或改色、
裁剪、加水印的变体）同时出现在两侧造成泄漏。
"""
from pathlib import Path

from PIL import Image

DEFAULT_HASH_SIZE = 8
DEFAULT_THRESHOLD = 5


def dhash(path, *, size=DEFAULT_HASH_SIZE):
    """差值哈希：返回 16 进制字符串（size=8 时为 64 位）。"""
    if size < 2:
        raise ValueError("Invalid hash size")
    with Image.open(path) as image:
        small = image.convert("L").resize((size + 1, size), Image.LANCZOS)
        pixels = small.tobytes()
    bits = 0
    for row in range(size):
        offset = row * (size + 1)
        for col in range(size):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:0{size * size // 4}x}"


def hamming(left, right):
    """两个哈希的汉明距离。"""
    try:
        return (int(left, 16) ^ int(right, 16)).bit_count()
    except (TypeError, ValueError):
        raise ValueError("Invalid hash value")


def group_near_duplicates(hashes, *, threshold=DEFAULT_THRESHOLD):
    """并查集分组；hashes 为 {key: hash}，返回 [[key, ...], ...]（按字典序稳定排序）。"""
    if threshold < 0:
        raise ValueError("Invalid threshold")
    keys = sorted(hashes)
    parent = {key: key for key in keys}

    def find(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for index, left in enumerate(keys):
        for right in keys[index + 1:]:
            if hamming(hashes[left], hashes[right]) <= threshold:
                union(left, right)
    groups = {}
    for key in keys:
        groups.setdefault(find(key), []).append(key)
    return sorted(groups.values(), key=lambda group: group[0])


def hash_images(root, names):
    """对 {name: 相对路径} 求哈希；文件缺失或损坏直接抛错，不静默跳过。"""
    root = Path(root)
    result = {}
    for name, relative in names.items():
        path = root / relative
        if not path.is_file():
            raise FileNotFoundError(path)
        result[name] = dhash(path)
    return result