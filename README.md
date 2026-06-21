# BatSpeed — 打撃動画からバットスピードを算出する Web アプリ

息子の野球の練習動画(スマホのスロー撮影)から、スイングの最大バットスピードを
算出する個人用 Web アプリ。最終的に Google Cloud Run へデプロイして家族で使う。

## コンセプト / 計測方式

ピクセル上の動きを実世界の速度(km/h)に変換するため、**半自動方式**を採用:

1. **キャリブレーション** — バットが静止しているフレームで根本と先端を2点指定し、
   既知のバット全長(cm)から「1ピクセル = 何 cm か(`cm_per_px`)」を求める。
2. **追跡** — スイング開始直前のフレームでバットヘッドを1点指定し、
   OpenCV の CSRT トラッカーでフレームごとに自動追跡する。
3. **速度計算** — フレーム間の移動量(px) × `cm_per_px` ÷ フレーム間時間(`1/fps`)で
   各瞬間速度を求め、その最大値を「最大バットスピード」とする。

> 速度精度は **フレームレート** に直結する。スマホのスロー撮影(120〜240fps)を推奨。

## 開発ロードマップ

| Phase | 内容 | 状態 |
|------|------|------|
| 1 | アルゴリズム検証(ローカル CLI) | ✅ 実装済み |
| 2 | API 化(FastAPI: アップロード / 解析) | 未着手 |
| 3 | 最小フロントエンド(Canvas でクリック指定 + 結果表示) | 未着手 |
| 4 | Cloud Run デプロイ(Docker + IAM 認証で家族限定公開) | 未着手 |
| 5 | 改善(追跡補正 UI / 複数スイング / 履歴保存) | 未着手 |

## ディレクトリ構成

```
batspeed/        コアライブラリ(Web からも再利用)
  core.py        キャリブレーション・追跡・速度計算
  cli.py         Phase 1 検証用 CLI
tests/           単体テスト(速度計算ロジック, cv2 不要)
samples/         入力動画置き場(git 管理外)
output/          解析結果の出力先(git 管理外)
```

## セットアップ

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Phase 1: ローカルで検証する

動画を `samples/` に置いて実行する。

**GUI でクリック指定(ローカル PC 推奨):**

```bash
python -m batspeed.cli samples/swing.mp4 --bat-length 84
# 1) キャリブ: バット根本→先端を2点クリック
# 2) 追跡開始: バットヘッドを1点クリック
```

**座標を直接渡す(ヘッドレス / 自動検証):**

```bash
python -m batspeed.cli samples/swing.mp4 --bat-length 84 \
    --calib 100,200 100,500 --head 120,180 \
    --start-frame 30 --end-frame 90
```

出力(`output/`):
- `*_tracked.mp4` … 追跡点を重畳した確認用動画
- `*_speed.png` … 速度カーブのグラフ
- `*_result.json` … 最大速度・追跡点・速度系列の JSON

### 主なオプション

| オプション | 説明 |
|-----------|------|
| `--bat-length` | キャリブ2点間の実寸(cm)。必須 |
| `--start-frame` / `--end-frame` | 追跡する区間(スイング前後に絞ると精度・速度↑) |
| `--box-size` | 追跡ボックスの一辺(px)。ヘッドの見かけの大きさに合わせる |
| `--smooth` | 速度の移動平均窓(奇数, 1 で無効)。高 fps のノイズ低減 |

## テスト

```bash
python tests/test_core_math.py     # もしくは: python -m pytest tests/
```

## 次のステップ(Phase 2 の設計メモ)

- FastAPI で `POST /upload`(動画→先頭フレーム返却)/ `POST /analyze`(座標+バット長→結果)を用意。
- 短いスロー動画なら同期処理で十分(Cloud Run のタイムアウトは延長可)。
- 家族限定のため、アプリ独自の認証を作り込むより
  **Cloud Run の IAM 認証(`--no-allow-unauthenticated`)+ 家族の Google アカウントを invoker に追加** が低コスト。
