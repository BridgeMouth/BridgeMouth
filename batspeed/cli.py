"""Phase 1: ローカルでバットスピード算出ロジックを検証する CLI。

使い方の流れ:

1. 動画を用意する(スマホのスロー撮影, 120-240fps 推奨)。
2. 本スクリプトを実行する。
3. 表示されたフレーム上でクリックして座標を指定する:
   - キャリブレーション: バットの根本→先端の順に2点クリック
   - 追跡開始点: スイング開始直前のフレームでバットヘッドを1点クリック
4. 追跡・速度計算が走り、結果(最大バットスピード)と
   確認用の注釈付き動画・速度グラフが output/ に出力される。

GUI を使わず座標を直接渡して回すこと(ヘッドレス検証)も可能:

    python -m batspeed.cli VIDEO --bat-length 84 \
        --calib 100,200 100,500 --head 120,180 \
        --start-frame 30 --end-frame 90

座標は "x,y" 形式(ピクセル)。
"""

from __future__ import annotations

import argparse
import json
import os
from typing import List, Optional, Tuple

from .core import analyze, Point


def _parse_xy(s: str) -> Point:
    x, y = s.split(",")
    return (float(x), float(y))


def _pick_points_interactive(
    video_path: str, frame_index: int, n: int, prompt: str
) -> List[Point]:
    """OpenCV ウィンドウ上でクリックして n 点を取得する(ローカル実行用)。"""
    import cv2  # ローカルでのみ必要

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise FileNotFoundError(f"動画を開けません: {video_path}")
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise ValueError(f"フレーム {frame_index} を読み込めません")

    points: List[Point] = []
    win = f"{prompt} ({n}点クリック → 何かキーで確定)"

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN and len(points) < n:
            points.append((float(x), float(y)))
            cv2.circle(frame, (x, y), 5, (0, 255, 255), -1)
            if len(points) >= 2:
                cv2.line(
                    frame,
                    tuple(map(int, points[-2])),
                    tuple(map(int, points[-1])),
                    (0, 255, 255),
                    2,
                )
            cv2.imshow(win, frame)

    cv2.namedWindow(win)
    cv2.setMouseCallback(win, on_mouse)
    cv2.imshow(win, frame)
    while len(points) < n:
        if cv2.waitKey(20) != -1 and len(points) >= n:
            break
        if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
            break
    cv2.waitKey(1)
    cv2.destroyWindow(win)
    if len(points) < n:
        raise RuntimeError(f"{n}点の指定が完了しませんでした")
    return points


def _save_speed_graph(result, out_path: str) -> Optional[str]:
    """速度カーブを PNG で保存する(matplotlib が無ければスキップ)。"""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib 未導入のため速度グラフはスキップしました")
        return None

    if not result.speeds:
        return None
    ts = [s.time_s for s in result.speeds]
    vs = [s.speed_kmh for s in result.speeds]
    plt.figure(figsize=(8, 4))
    plt.plot(ts, vs, marker="o", ms=3)
    plt.axhline(result.max_speed_kmh, color="r", ls="--", lw=1)
    plt.scatter([result.max_speed_at_s], [result.max_speed_kmh], color="r", zorder=5)
    plt.title(f"バットスピード (最大 {result.max_speed_kmh:.1f} km/h)")
    plt.xlabel("時間 [s]")
    plt.ylabel("速度 [km/h]")
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(out_path, dpi=120)
    plt.close()
    return out_path


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="バットスピード算出ロジックの検証(Phase 1)")
    p.add_argument("video", help="入力動画のパス")
    p.add_argument(
        "--bat-length",
        type=float,
        required=True,
        help="キャリブレーション2点間の実寸(cm)。例: バット全長 84",
    )
    p.add_argument("--calib", nargs=2, metavar=("X,Y", "X,Y"),
                   help="キャリブレーション2点(指定するとGUIをスキップ)")
    p.add_argument("--head", metavar="X,Y",
                   help="追跡開始点(指定するとGUIをスキップ)")
    p.add_argument("--start-frame", type=int, default=0, help="追跡開始フレーム")
    p.add_argument("--end-frame", type=int, default=None, help="追跡終了フレーム")
    p.add_argument("--box-size", type=int, default=40, help="追跡ボックスの一辺(px)")
    p.add_argument("--smooth", type=int, default=3, help="速度の移動平均窓(奇数, 1で無効)")
    p.add_argument("--outdir", default="output", help="出力ディレクトリ")
    args = p.parse_args(argv)

    os.makedirs(args.outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(args.video))[0]
    annotated = os.path.join(args.outdir, f"{base}_tracked.mp4")
    graph = os.path.join(args.outdir, f"{base}_speed.png")
    result_json = os.path.join(args.outdir, f"{base}_result.json")

    # 座標の取得: 引数があればそれを使い、無ければGUIでクリック。
    if args.calib and args.head:
        calib = [_parse_xy(args.calib[0]), _parse_xy(args.calib[1])]
        head = _parse_xy(args.head)
    else:
        calib = _pick_points_interactive(
            args.video, args.start_frame, 2, "キャリブレーション: 根本→先端"
        )
        head = _pick_points_interactive(
            args.video, args.start_frame, 1, "追跡開始: バットヘッド"
        )[0]

    print("解析中...")
    result = analyze(
        video_path=args.video,
        calib_p1=calib[0],
        calib_p2=calib[1],
        bat_length_cm=args.bat_length,
        head_point=head,
        start_frame=args.start_frame,
        end_frame=args.end_frame,
        box_size=args.box_size,
        smooth_window=args.smooth,
        annotated_out=annotated,
    )

    _save_speed_graph(result, graph)
    with open(result_json, "w", encoding="utf-8") as f:
        json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)

    print("=" * 48)
    print(f"  fps           : {result.fps:.1f}")
    print(f"  cm/px         : {result.cm_per_px:.4f}")
    print(f"  追跡フレーム数: {len(result.track)}")
    print(f"  最大バットスピード: {result.max_speed_kmh:.1f} km/h "
          f"(= {result.max_speed_kmh / 1.609:.1f} mph)")
    print(f"  ピーク時刻    : {result.max_speed_at_s:.3f} s")
    print("=" * 48)
    print(f"注釈付き動画: {annotated}")
    print(f"速度グラフ  : {graph}")
    print(f"結果JSON    : {result_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
