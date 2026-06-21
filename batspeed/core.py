"""バットスピード算出のコアロジック。

処理の流れ(MVP / 半自動方式):

1. キャリブレーション
   バットが静止しているフレームで根本と先端の2点を指定し、
   既知のバット全長(cm)から「1ピクセル何 cm か(cm_per_px)」を求める。

2. 追跡
   スイング開始直前のフレームでバットヘッド位置を1点指定し、
   OpenCV の物体トラッカー(CSRT)でフレームごとに自動追跡する。

3. 速度計算
   フレーム間のピクセル移動量 × cm_per_px ÷ フレーム間時間(1/fps)
   で各フレームの速度を求め、最大値を「最大バットスピード」とする。

このモジュールは GUI を持たない。座標の指定(クリック)は CLI や Web 側の
責務とし、ここは「数値が与えられたら計算する」ことに徹する。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Tuple

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except ImportError:  # pragma: no cover - 速度計算の単体テストは cv2 不要
    cv2 = None  # type: ignore
    np = None  # type: ignore


# --- データ型 -------------------------------------------------------------

Point = Tuple[float, float]  # (x, y) ピクセル座標


@dataclass
class TrackPoint:
    """1フレーム分の追跡結果。"""

    frame_index: int
    time_s: float
    x: float
    y: float
    ok: bool = True  # トラッカーが追跡に成功したか


@dataclass
class SpeedSample:
    """連続する2フレーム間から求めた瞬間速度。"""

    frame_index: int  # 後ろ側のフレーム番号
    time_s: float
    speed_kmh: float
    speed_ms: float


@dataclass
class AnalysisResult:
    """解析全体の結果。Web 側はこれを JSON 化して返す想定。"""

    fps: float
    cm_per_px: float
    bat_length_cm: float
    max_speed_kmh: float
    max_speed_at_s: float
    track: List[TrackPoint] = field(default_factory=list)
    speeds: List[SpeedSample] = field(default_factory=list)
    annotated_video_path: Optional[str] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


# --- 1. キャリブレーション ------------------------------------------------

def compute_cm_per_px(p1: Point, p2: Point, real_length_cm: float) -> float:
    """既知の長さの2点(px)から cm/px の換算比を求める。

    p1, p2 : バット根本と先端など、実寸が分かっている2点のピクセル座標。
    real_length_cm : その2点間の実際の長さ(cm)。
    """
    if real_length_cm <= 0:
        raise ValueError("real_length_cm は正の数で指定してください")
    dist_px = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    if dist_px <= 0:
        raise ValueError("2点が同一座標です。離れた2点を指定してください")
    return real_length_cm / dist_px


# --- 3. 速度計算 ----------------------------------------------------------

def compute_speeds(
    track: List[TrackPoint],
    cm_per_px: float,
    smooth_window: int = 1,
) -> List[SpeedSample]:
    """追跡点の系列から各フレーム間の速度を求める。

    track : 時系列順(frame_index 昇順)の追跡点。ok=False の点は欠損として
            前後の有効点をまたいで速度計算する。
    cm_per_px : compute_cm_per_px の戻り値。
    smooth_window : 速度系列に対する移動平均の窓幅(奇数推奨, 1 で無効)。
                    高フレームレートのノイズ低減用。
    """
    valid = [t for t in track if t.ok]
    samples: List[SpeedSample] = []
    for prev, cur in zip(valid, valid[1:]):
        dt = cur.time_s - prev.time_s
        if dt <= 0:
            continue
        dist_px = math.hypot(cur.x - prev.x, cur.y - prev.y)
        dist_cm = dist_px * cm_per_px
        speed_ms = (dist_cm / 100.0) / dt
        speed_kmh = speed_ms * 3.6
        samples.append(
            SpeedSample(
                frame_index=cur.frame_index,
                time_s=cur.time_s,
                speed_kmh=speed_kmh,
                speed_ms=speed_ms,
            )
        )

    if smooth_window and smooth_window > 1 and len(samples) >= smooth_window:
        samples = _smooth(samples, smooth_window)
    return samples


def _smooth(samples: List[SpeedSample], window: int) -> List[SpeedSample]:
    """速度系列に単純移動平均をかける(端は窓を縮めて対応)。"""
    half = window // 2
    out: List[SpeedSample] = []
    for i, s in enumerate(samples):
        lo = max(0, i - half)
        hi = min(len(samples), i + half + 1)
        chunk = samples[lo:hi]
        avg_ms = sum(c.speed_ms for c in chunk) / len(chunk)
        out.append(
            SpeedSample(
                frame_index=s.frame_index,
                time_s=s.time_s,
                speed_ms=avg_ms,
                speed_kmh=avg_ms * 3.6,
            )
        )
    return out


def max_speed(samples: List[SpeedSample]) -> Tuple[float, float]:
    """最大速度(km/h)とその時刻(s)を返す。空なら (0, 0)。"""
    if not samples:
        return 0.0, 0.0
    peak = max(samples, key=lambda s: s.speed_kmh)
    return peak.speed_kmh, peak.time_s


# --- 2. 追跡 --------------------------------------------------------------

def _create_tracker():
    """利用可能な CSRT トラッカーを生成する(OpenCV のバージョン差を吸収)。"""
    if cv2 is None:
        raise RuntimeError("OpenCV(cv2) が必要です。requirements を確認してください")
    # OpenCV 4.5.1+ は cv2.TrackerCSRT_create、contrib 版は cv2.legacy 配下。
    if hasattr(cv2, "TrackerCSRT_create"):
        return cv2.TrackerCSRT_create()
    if hasattr(cv2, "legacy") and hasattr(cv2.legacy, "TrackerCSRT_create"):
        return cv2.legacy.TrackerCSRT_create()
    raise RuntimeError(
        "CSRT トラッカーが見つかりません。opencv-contrib-python を導入してください"
    )


def track_bat_head(
    video_path: str,
    start_point: Point,
    start_frame: int = 0,
    end_frame: Optional[int] = None,
    box_size: int = 40,
    annotated_out: Optional[str] = None,
) -> Tuple[List[TrackPoint], float]:
    """指定フレームのバットヘッド位置から CSRT で追跡する。

    video_path : 入力動画。
    start_point : 追跡開始フレームでのバットヘッドのピクセル座標。
    start_frame : 追跡開始フレーム番号。
    end_frame : 追跡終了フレーム番号(None なら最後まで)。
    box_size : 追跡用バウンディングボックスの一辺(px)。バットヘッドの
               見かけの大きさに合わせて調整する。
    annotated_out : 指定すると追跡点を重畳した確認用動画を書き出す。

    戻り値 : (追跡点リスト, fps)
    """
    if cv2 is None:
        raise RuntimeError("OpenCV(cv2) が必要です。requirements を確認してください")

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise FileNotFoundError(f"動画を開けません: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    if fps <= 0:
        cap.release()
        raise ValueError(
            "動画から fps を取得できません。スロー動画のメタデータを確認してください"
        )
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if end_frame is None or end_frame > total > 0:
        end_frame = total

    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
    ok, frame = cap.read()
    if not ok:
        cap.release()
        raise ValueError(f"開始フレーム {start_frame} を読み込めません")

    half = box_size / 2.0
    bbox = (start_point[0] - half, start_point[1] - half, float(box_size), float(box_size))
    tracker = _create_tracker()
    tracker.init(frame, tuple(map(int, bbox)))

    writer = None
    if annotated_out:
        h, w = frame.shape[:2]
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(annotated_out, fourcc, fps, (w, h))

    track: List[TrackPoint] = []
    frame_index = start_frame

    def record(idx: int, bb, ok_flag: bool):
        cx = bb[0] + bb[2] / 2.0
        cy = bb[1] + bb[3] / 2.0
        track.append(
            TrackPoint(
                frame_index=idx,
                time_s=idx / fps,
                x=cx,
                y=cy,
                ok=ok_flag,
            )
        )
        return cx, cy

    cx, cy = record(frame_index, bbox, True)
    if writer is not None:
        _draw(frame, bbox, (cx, cy), True)
        writer.write(frame)

    while frame_index + 1 < end_frame:
        ok, frame = cap.read()
        if not ok:
            break
        frame_index += 1
        tracked, bb = tracker.update(frame)
        cx, cy = record(frame_index, bb, bool(tracked))
        if writer is not None:
            _draw(frame, bb, (cx, cy), bool(tracked))
            writer.write(frame)

    cap.release()
    if writer is not None:
        writer.release()

    return track, fps


def _draw(frame, bb, center, ok_flag: bool) -> None:
    """確認用フレームに追跡ボックスと中心点を描画する。"""
    color = (0, 255, 0) if ok_flag else (0, 0, 255)
    x, y, w, h = map(int, bb)
    cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
    cv2.circle(frame, (int(center[0]), int(center[1])), 4, color, -1)


# --- まとめ --------------------------------------------------------------

def analyze(
    video_path: str,
    calib_p1: Point,
    calib_p2: Point,
    bat_length_cm: float,
    head_point: Point,
    start_frame: int = 0,
    end_frame: Optional[int] = None,
    box_size: int = 40,
    smooth_window: int = 3,
    annotated_out: Optional[str] = None,
) -> AnalysisResult:
    """キャリブレーション→追跡→速度計算を一括実行する。

    calib_p1, calib_p2 : 既知長(バット全長など)の2点。
    bat_length_cm : その2点間の実寸(cm)。
    head_point : 追跡開始フレームでのバットヘッド座標。
    その他は track_bat_head / compute_speeds を参照。
    """
    cm_per_px = compute_cm_per_px(calib_p1, calib_p2, bat_length_cm)
    track, fps = track_bat_head(
        video_path,
        start_point=head_point,
        start_frame=start_frame,
        end_frame=end_frame,
        box_size=box_size,
        annotated_out=annotated_out,
    )
    speeds = compute_speeds(track, cm_per_px, smooth_window=smooth_window)
    peak_kmh, peak_at = max_speed(speeds)
    return AnalysisResult(
        fps=fps,
        cm_per_px=cm_per_px,
        bat_length_cm=bat_length_cm,
        max_speed_kmh=peak_kmh,
        max_speed_at_s=peak_at,
        track=track,
        speeds=speeds,
        annotated_video_path=annotated_out,
    )
