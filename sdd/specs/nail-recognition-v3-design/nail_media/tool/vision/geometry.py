"""Geometry only; caller must verify landmarks and perspective."""
import math

def free_edge_ratio(root, fingertip, tip, *, reliable=False):
    if not reliable:
        return None
    try:
        axis = (tip[0]-root[0], tip[1]-root[1])
        norm = math.hypot(*axis)
        if not norm or not math.isfinite(norm):
            return None
        bed = sum((fingertip[i]-root[i])*axis[i] for i in range(2))/norm
        if not math.isfinite(bed) or bed <= 0 or bed > norm:
            return None
        return (norm-bed)/bed
    except (TypeError, ValueError, IndexError):
        return None
