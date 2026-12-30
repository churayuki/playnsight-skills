# Playnsight · Tennis video skills for Codex

テニスの試合動画からポイントを確認し、待ち時間をカットしたスコア付き動画を作れます。試合の記録はPlaynsightに取り込めます。

[日本語の使い方](https://playnsight.pages.dev/video-skill/) · [English guide](https://playnsight.pages.dev/en/video-skill/) · [한국어 안내](https://playnsight.pages.dev/ko/video-skill/)

## ダウンロード

[公式サイト](https://playnsight.pages.dev/video-skill/) と [GitHub Releases](https://github.com/churayuki/playnsight-skills/releases) に同じMac版・Windows版のZIPを置いています。使うOSのZIPを展開して `START.html` を開き、案内に沿ってCodexのローカルプロジェクトで使ってください。GitHubの「Code → Download ZIP」には両OSのファイルが入っています。

## 実行前に中身を確認する

このリポジトリは配布用ZIPを展開した内容です。過去の版は、ダウンロードしたファイル名の版番号に対応するタグを選んでください。

| 確認したいもの | Mac | Windows |
| --- | --- | --- |
| Codexへの指示 | [AGENTS.md](Playnsight-Mac/AGENTS.md) | [AGENTS.md](Playnsight-Windows/AGENTS.md) |
| 初期設定と取得先・ハッシュ値 | [セットアップ](Playnsight-Mac/skills/playnsight-setup/scripts/) | [セットアップ](Playnsight-Windows/skills/playnsight-setup/scripts/) |
| 動画解析・ポイント確認 | [解析](Playnsight-Mac/skills/playnsight-video/) | [解析](Playnsight-Windows/skills/playnsight-video/) |
| 動画の書き出し | [編集](Playnsight-Mac/skills/playnsight-edit/) | [編集](Playnsight-Windows/skills/playnsight-edit/) |
| アプリへの取り込み | [取り込み](Playnsight-Mac/skills/playnsight-import/) | [取り込み](Playnsight-Windows/skills/playnsight-import/) |
| 利用条件と外部ソフトウェア | [Macの利用条件](Playnsight-Mac/skills/playnsight-setup/NOTICE.txt) | [Windowsの利用条件](Playnsight-Windows/skills/playnsight-setup/NOTICE.txt) |

初期設定ではPythonやFFmpegなどを別途ダウンロードします。取得先とSHA-256はセットアップフォルダ内の `.lock` ファイルに記載しています。Codexの利用には通信が必要で、AIが画像や音声をオンラインで処理する場合があります。試合映像の利用に必要な同意を得てください。

### ZIPの照合

[SHA256SUMS](SHA256SUMS) の該当するファイルの値と、次のコマンドで計算した値を比較できます。ZIPを保存したフォルダで実行します。

**Mac**

```sh
shasum -a 256 Playnsight-Mac-0.1.0-dev.17.zip
```

**Windows（PowerShell）**

```powershell
Get-FileHash .\Playnsight-Windows-0.1.0-dev.17.zip -Algorithm SHA256
```

一致した場合、配布時と同じZIPであることを確認できます。コードや外部ソフトウェアの安全性を保証するものではありません。

## 利用と問い合わせ

個人利用と自分用の改変は無料です。再配布・販売や商用サービスでの利用には事前の許可が必要です。上記の利用条件をご確認ください。Codexの料金は別途かかる場合があります。

不具合の報告にはOS、版番号、再現手順を添えてください。公開のIssueには試合動画、個人情報、試合記録、QRコード、設定済みフォルダを載せないでください。

## English

Download the Mac or Windows ZIP from [Releases](https://github.com/churayuki/playnsight-skills/releases) and open `START.html` after extraction. Each OS folder shows the exact files shipped in its ZIP. Setup downloads additional software. Review the scripts, dependency locks and terms above before use. Personal use and personal modifications are free. Redistribution, sales and commercial services require prior permission.
