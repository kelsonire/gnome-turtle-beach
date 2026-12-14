# Kone XP Air Battery for GNOME

[English](README.md) | 日本語

Turtle Beach（旧ROCCAT）Kone XP Airマウスのバッテリー残量を、GNOMEの上部バーに表示する拡張機能です。公式のSwarm IIはWindows専用で、GNOMEの電源管理（UPower）にもこのマウスは出てこないため、Ubuntuで残量を確認できるように作りました。

![上部バーにマウスのアイコンと「80%」、メニューに「Kone XP Air 80%」「On battery · Updated 16:29」と「Refresh」が表示される](docs/ui-preview.png)

メニューとメッセージは英語で表示されます。

## できること

- 上部バーにマウスのアイコンとバッテリー残量（%）を表示する
- 充電中は充電アイコンを表示する
- 残量が20%以下で、充電していないときは数字を赤で表示する
- 5分ごと、およびメニューを開いたときに残量を読み直す
- マウスがスリープ中や範囲外のときは、最後に読んだ値を薄く表示し、1分ごとに再確認する
- 端末からコマンドで残量を確認する

マウスの設定は一切変更しません。送るのは状態の読み取り要求だけです。

## 動作環境

| 項目 | 条件 |
| --- | --- |
| デスクトップ | Ubuntu 26.04 / GNOME Shell 50 / Wayland |
| マウス | Turtle Beach Kone XP Air（ワイヤレスレシーバー `10f5:5017`） |
| Python | 3.10以降（Ubuntuの `/usr/bin/python3` を使用。追加パッケージは不要） |

USBケーブルでPCに直接つないだ場合（`10f5:5015`）にも対応するように作っていますが、実機では未検証です。

## インストール

```sh
git clone https://github.com/kelsonire/gnome-turtle-beach.git
cd gnome-turtle-beach
# デスクトップユーザーにマウスのUSBアクセスを許可する
sudo install -m 0644 udev/70-kone-xp-air-battery.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
# 拡張をビルドしてインストールする
make install
```

**ログアウトして再ログイン**し、`gnome-extensions enable kone-xp-air-battery@local` を実行すると、上部バーにマウスのアイコンと残量が表示されます。

### コマンドから確認する

```sh
/usr/bin/python3 extension/kone_battery.py status          # Kone XP Air (wireless): 80% (on battery)
/usr/bin/python3 extension/kone_battery.py status --json   # 拡張機能が読むJSON
```

## うまくいかないとき

| 表示されるメッセージ | 対処 |
| --- | --- |
| No Kone XP Air found | レシーバーまたはUSBケーブルの接続を確認します。 |
| No permission to access the USB device | [インストール](#インストール)の`sudo`のコマンドを実行し、レシーバーを抜き差しします。 |
| The mouse is asleep or out of range | マウスを動かしてスリープを解除します。1分以内に再確認されます。 |
| The receiver is not responding | レシーバーを抜き差しします。 |

残量の数値はマウス本体が報告する値をそのまま表示しています。Windows版のソフトでも、残量表示は細かく変化しないという報告があります。

## 無効化・削除

```sh
gnome-extensions disable kone-xp-air-battery@local
gnome-extensions uninstall kone-xp-air-battery@local
sudo rm /etc/udev/rules.d/70-kone-xp-air-battery.rules
sudo udevadm control --reload-rules
```

## 開発者向け

### 構成

```text
上部バーのインジケーター（extension.js）
  │  5分ごと・メニューを開いたときに子プロセスを起動し、結果をJSONで受け取る
  ▼
USB HIDヘルパー（kone_battery.py）
  │  /dev/hidraw* のFeature Report 0x06を読み書きする
  ▼
Kone XP Air レシーバー → マウス
```

- `extension/extension.js`: GNOME Shellの上部バーインジケーター。USB通信は非同期の子プロセスで行うため、待っている間も画面は止まりません。
- `extension/kone_battery.py`: 標準ライブラリだけで動くUSB HIDヘルパー。設定用インターフェース（Generic Desktop / System Control のコレクション）を探し、状態要求 `06 01 44 07` を送って、応答 `06 01 44 08 <長さ> <payload>` の `payload[2]` を残量として読みます。`payload[0]` はマウスの接続状態、`payload[1]` が0なら充電中です。
- `udev/70-kone-xp-air-battery.rules`: レシーバー・ケーブル・充電ドックのアクセス権設定。

### テスト

```sh
make test        # 単体テストとextension.jsの構文チェック（Node.jsが必要）
make shell-test  # 隔離したヘッドレスのGNOMEセッションでUIを検証
```

`make shell-test`は`dist/ui-preview.png`にスクリーンショットを保存します。READMEの画像`docs/ui-preview.png`は、これをクロップしたものです。

## 参考資料

- [Kone XP Air Manager for macOS](https://github.com/Keksuccino/Kone-XP-Air-Manager-MacOS): 通信形式（状態コマンド `0x44`、レシーバー接続確認）の参照元。
- [gnome-eizo-brightness](https://github.com/kelsonire/gnome-eizo-brightness): 同じ構成のGNOME拡張。
- [Linux hidraw API](https://www.kernel.org/doc/html/latest/hid/hidraw.html): Feature Reportの読み書き。
