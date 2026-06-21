"""速度計算ロジックの単体テスト(cv2 不要)。

実行: python -m pytest tests/  または  python tests/test_core_math.py
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from batspeed.core import (  # noqa: E402
    TrackPoint,
    compute_cm_per_px,
    compute_speeds,
    max_speed,
)


def test_compute_cm_per_px_horizontal():
    # 水平に 100px 離れた2点が実寸 84cm なら 0.84 cm/px
    ratio = compute_cm_per_px((0, 0), (100, 0), 84.0)
    assert math.isclose(ratio, 0.84, rel_tol=1e-9)


def test_compute_cm_per_px_diagonal():
    # (0,0)-(3,4) は 5px。実寸 50cm なら 10 cm/px
    ratio = compute_cm_per_px((0, 0), (3, 4), 50.0)
    assert math.isclose(ratio, 10.0, rel_tol=1e-9)


def test_compute_cm_per_px_rejects_same_point():
    try:
        compute_cm_per_px((5, 5), (5, 5), 50.0)
    except ValueError:
        return
    raise AssertionError("同一座標は ValueError になるべき")


def test_compute_speeds_constant_velocity():
    # 100fps, cm_per_px=1.0(=1px=1cm)。毎フレーム 10px=10cm 動く。
    # → 10cm/(1/100s) = 1000 cm/s = 10 m/s = 36 km/h
    fps = 100.0
    track = [
        TrackPoint(frame_index=i, time_s=i / fps, x=10.0 * i, y=0.0)
        for i in range(5)
    ]
    speeds = compute_speeds(track, cm_per_px=1.0, smooth_window=1)
    assert len(speeds) == 4
    for s in speeds:
        assert math.isclose(s.speed_ms, 10.0, rel_tol=1e-9)
        assert math.isclose(s.speed_kmh, 36.0, rel_tol=1e-9)


def test_compute_speeds_skips_failed_points():
    fps = 100.0
    track = [
        TrackPoint(0, 0.00, 0.0, 0.0, ok=True),
        TrackPoint(1, 0.01, 999.0, 0.0, ok=False),  # 欠損: 無視される
        TrackPoint(2, 0.02, 20.0, 0.0, ok=True),
    ]
    speeds = compute_speeds(track, cm_per_px=1.0, smooth_window=1)
    # 有効点は frame0(x=0)と frame2(x=20)。dt=0.02s, 20cm → 10 m/s
    assert len(speeds) == 1
    assert math.isclose(speeds[0].speed_ms, 10.0, rel_tol=1e-9)


def test_max_speed_picks_peak():
    fps = 100.0
    xs = [0, 5, 25, 30]  # フレーム間移動: 5,20,5 px
    track = [TrackPoint(i, i / fps, float(x), 0.0) for i, x in enumerate(xs)]
    speeds = compute_speeds(track, cm_per_px=1.0, smooth_window=1)
    peak_kmh, peak_at = max_speed(speeds)
    # 最大は 20px/frame の区間: 20cm/0.01s=20m/s=72km/h, frame2(t=0.02)
    assert math.isclose(peak_kmh, 72.0, rel_tol=1e-9)
    assert math.isclose(peak_at, 0.02, rel_tol=1e-9)


def test_max_speed_empty():
    assert max_speed([]) == (0.0, 0.0)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {e}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    raise SystemExit(1 if failed else 0)
