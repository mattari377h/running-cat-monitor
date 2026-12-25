# 走る猫モニター / Running Cat Monitor

Ubuntu（GNOME）および Linux Mint（Cinnamon）のシステムトレイ／パネル上で、PC の負荷に応じて走るキャラクターを表示する軽量常駐システムモニターです。

> 本アプリは **RunCat（© Takuto Nakamura / `@Kyome22`）** から着想を得て独自に作成した別プロジェクトです（本家とは無関係です）。コード・同梱 SVG アセットはすべて独自作成です。

## 主な特徴

- **4指標の独立表示切替**: `CPU (%)` / `温度 (℃)` / `電力 (W)` / `メモリ (%)` を自由に複数表示
- **負荷連動アニメーション**: 選択中の指標を `0–100%` に正規化（温度 `35–95℃`、電力 `4–35W`）し、平均負荷率に応じて走行速度を自動調整
- **テーマ・色・サイズ変更**: 白黒ねこ（`cat_mono`）・剣士ねこ（`cat_sword`）・窓ふきねこ（`cat_wipe`）・シンプル（`default`）を同梱。5色・5段階サイズ（65%〜130%）に対応
- **好きな GIF を取り込み可能**: 設定画面から GIF/画像をインポートし、パネル上でアニメーション表示（最大 20 MB / 最大 60 フレーム）
- **Ubuntu / Linux Mint 両対応**: `AyatanaAppIndicator3`（または `AppIndicator3`）と `XApp.StatusIcon` を自動判別
- **オフライン完結・軽量設計**: 外部通信なし・`shell=True` なし・`0700`/`0600` 権限管理

## 動作確認環境

- Ubuntu（GNOME + `gnome-shell-extension-appindicator` 等）
- Linux Mint（Cinnamon）

※上記以外のデスクトップ環境・ディストリビューションでは未検証です。

## 必要パッケージ

### Ubuntu / Linux Mint

```bash
sudo apt update
sudo apt install -y \
  python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 \
  gir1.2-ayatanaappindicator3-0.1 python3-psutil python3-pil
```

Linux Mint（Cinnamon）で `XApp.StatusIcon` を使う場合は必要に応じて以下もインストールしてください：

```bash
sudo apt install -y gir1.2-xapp-1.0
```

## 使い方

```bash
git clone https://github.com/mattari377h/running-cat-monitor.git
cd running-cat-monitor
python3 running_cat_monitor.py
```

### 自動起動（任意）

`~/.config/autostart/running-cat-monitor.desktop` を作成し、`Exec=python3 /path/to/running-cat-monitor/running_cat_monitor.py` を指定してください。

## カスタムテーマ追加

`themes/<name>/` または `~/.local/share/running_cat_monitor/themes/<name>/` に以下を配置します。

- `manifest.json`: `{"name": "テーマ名", "default_color": "#ffffff", "sleep_threshold": 3.0}`
- `frame_0.svg`, `frame_1.svg`, ...（`.png` も可）
- `sleep.svg`（任意）

設定画面の GIF インポート機能を使う場合は Pillow（`python3-pil`）が必要です。

## セキュリティ上の注意

- 本アプリ自体は外部通信・任意コマンド実行を行いません。
- ユーザー自身で追加するカスタムテーマ（SVG / GIF / 画像）は、信頼できるローカルファイルのみ使用してください。

## 関連リンク

- YouTube チャンネル（ミルのジャンク箱）: 開発実録動画を公開予定
- X (Twitter): https://twitter.com/Miru_YouTube
- Blog: https://oboe377h.hatenablog.com

## License

MIT License — see [LICENSE](LICENSE).

## Attribution / Inspiration

Inspired by **RunCat** (© Takuto Nakamura / `@Kyome22`). This repository contains no code or image assets from RunCat.
