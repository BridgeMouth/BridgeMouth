"""batspeed: 野球の打撃動画からバットスピードを算出するコアライブラリ。

このパッケージは「動画処理・追跡・速度計算」のコアロジックだけを持ち、
CLI(Phase 1 検証)や FastAPI(Phase 2 以降)から再利用される。
"""

from .core import (
    Point,
    TrackPoint,
    SpeedSample,
    AnalysisResult,
    compute_cm_per_px,
    compute_speeds,
    track_bat_head,
    analyze,
)

__all__ = [
    "Point",
    "TrackPoint",
    "SpeedSample",
    "AnalysisResult",
    "compute_cm_per_px",
    "compute_speeds",
    "track_bat_head",
    "analyze",
]

__version__ = "0.1.0"
