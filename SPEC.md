# 走る猫モニター（Running Cat Monitor）仕様書

## 1. 概要・目的
Ubuntu (GNOME + `ubuntu-appindicators`) および Linux Mint (Cinnamon) のシステムトレイ／上部パネル上で、システム負荷に応じた速度で走るキャラクターを表示し、CPU使用率・CPU温度・バッテリー消費電力・メモリ使用率を切替表示できる軽量常駐アプリ。

## 2. ディレクトリ構成
- `running_cat_monitor.py`: メインアプリ（Python 3 + GTK3 + `AyatanaAppIndicator3` / `XApp.StatusIcon` + `psutil`）
- `themes/<theme_name>/`: キャラクターテーマフォルダ（任意追加・色/キャラ変更可）
  - `manifest.json`: `{"name": "白黒ねこ", "default_color": "#ffffff", "sleep_threshold": 3.0}`
  - `frame_0.svg`, `frame_1.svg`, ..., `frame_n.svg`（アニメーション用 SVG/PNG）
  - `sleep.svg`（低負荷時の静止アイコン、任意）
- 設定ファイル: `~/.config/running_cat_monitor/config.json`（`0700`/`0600`）
- ユーザー追加テーマ（GIF取込先）: `~/.local/share/running_cat_monitor/themes/`（`0700`/`0600`）

## 3. 機能要件
1. **テーマ拡張性（色・キャラ・GIF取込）**:
   - `themes/` および `~/.local/share/running_cat_monitor/themes/` 配下を自動スキャンし、切替可能。
   - SVG は指定色（白・黒・オレンジ・シアン・ピンク）へ一時ディレクトリ（`/tmp/running_cat_monitor_icons_<uid>/`、`0700`）上で置換・キャッシュ。
   - GIF/画像ファイルの取込（最大 `20 MB`、最大 `60` フレーム、`64×64` PNG へ正規化）。
2. **メトリクス取得**:
   - CPU使用率 (`%`): `psutil.cpu_percent(interval=None)`
   - CPU温度 (`℃`): `psutil.sensors_temperatures()`（`coretemp` / `k10temp` / `acpitz` 優先、未取得時 `N/A`）
   - バッテリー消費電力 (`W`): `/sys/class/power_supply/BAT*/power_now` と `status`（デスクトップ環境では `AC`）
   - メモリ使用率 (`%`): `psutil.virtual_memory().percent`
3. **パネル表示・アニメーション制御**:
   - 4項目独立チェックボックス（`CPU (%)` / `温度 (℃)` / `電力 (W)` / `メモリ (%)`）で表示項目を選択。
   - 選択中メトリクスを `0–100%` へ正規化（温度 `35–95℃`、電力 `4–35W`）した平均負荷率に応じて、アニメーション間隔を約 `350ms`〜`60ms` へ可変。
4. **セキュリティ・堅牢性**:
   - ネットワーク待受なし・外部通信なし・`shell=True` 禁止・個人識別情報を含めない。
   - テーマ名や設定ファイル読込時は `Path.resolve()` 等でパストラバーサルを防止。
   - 一時アイコンディレクトリは symlink 拒否・所有者確認・`0700` 権限を強制。

## 4. 参考・リスペクト元
本プロジェクトは RunCat（© Takuto Nakamura / `@Kyome22`）から着想を得た独立プロジェクトです。コード・画像アセットは独自作成しています。
