# 動画解析から非公開の試合記録への引き継ぎ

## 計測値入りファイル v2

シングルスの計測値は [計測と取り込み](../playnsight-video/references/measurements.md) に従い、アプリ1.3.6の設定で .playnsight v1–v2 を確認する。以下のQRと通常ファイルの容量判定は計測なしの場合。v2は同じ試合の得点と計測値を1個のファイルで渡す。上限は256 KiB、4096点。

## 試合設定とQR v4

iOS 1.3.5（27）とAndroid 1.3.4（26）はQR v3まで。iOS TestFlight 1.3.6（28）はQR v4対応の内部テスト専用。旧形式で全設定を伝えられる場合はv1〜v3を使用する。TBなしは6–3でもQR v4が必要。5–5では次の通常ゲームで6–5になる。スコアだけでTBの有無を推測しない。

通常版・TestFlightは受取端末の設定「解析した試合のリンクを貼り付ける」に「QR v1–v4」と表示されることを確認した場合のみ、`prepare.py` の検査と発行、または `match.py` の `qr` / `finish --qr` に `--env prod --target-version 4` を指定する。既定のprodはv3まで。対応が不明なら発行せず、対応確認後に同じ確定版から再開する。開発版のリンクは通常版では使えない。240点または1900文字を超える試合は .playnsight ファイルに自動で切り替える。ファイル対応は別途確認し、点の削除・分割や試合IDの変更で回避しない。

Python 3.9以上とNode.js 18以上が必要。解析は work/match.json、確認は review-v2.html、確定は match.py finish、登録用ファイルは prepare.py を使う。モード以外のルールは v5 と同じキーで指定。次は6ゲーム先取、TBなしの例。footage.py init で `--games 6 --mode set --rules "$RULES"` とし、RULESには次の内容を保存する。

```json
{"sets_to_win":1,"win_by_two":false,"deuce_rule":"noAd","tiebreak":false,"tb_points":7,"tb_win_by_two":true,"final_set_format":"normal","input_mode":"detailed","first_server_id":"b","end_reason":"normal"}
```

- `mode=set` は games=4/6/8、sets_to_win=1/2/3、win_by_two は2差か先取。deuce_rule は noAd / semiAd / advantage。TBありなら2差は規定数、先取は規定数の1つ前で同数になった時に開始。tb_points は7/10、tb_win_by_two は2差か先取。なしなら同点でも通常ゲーム。final_set_format は normal、複数セット先取では matchTb7 / matchTb10 も可。最終マッチTBは常に2差。
- `mode=timed` は同じセット条件で sets_to_win=1、manual_end=false、timeLimit。複数セットを継続できる。`mode=tb` は独立TB。自動終了は7/10点・2差か先取。手動は tb_points=7、manual_end=true、manualEndConfirmed=true、legacyManual。終わらなかった試合を手動終了と推測しない。
- 中断終了 legacyInterrupted は endConfirmed=true。通常記録画面に棄権・中止ボタンはない。モデル上の retirement / abandoned は終了の明示確認 endConfirmed=true が必要。retirement のみ retirement_winner_id を必須とする。履歴の勝敗とレーティングの判定はアプリの各判定に従う。
- input_mode は detailed / simple。簡易は通常点の result（v5のscore_type）を空文字にし、エースとDFだけ分類する。rally=-1 は打数不明。サーバーと得点者、決まり方を確認し、未解決の矛盾を不明扱いで逃がさない。
- `mode=champion` は participants に参加順で player_id（a〜e）、player_name、任意の handedness を指定。3〜5名、champion_start_score は0/15。全点に server と receiver（チャンピオン）を明記。champion_events に event_no、after_point、event_type（participantPaused / participantResumed / roundInterrupted / sessionEnded）、player_id（休憩と復帰のみ）を記録し、最後の点の後に sessionEnded が必要。参加順の先頭IDはa。各点のサーバーとは独立。本人の位置は参加順、記録者は --observer。2人用の選手転送やStudioに流さない。
- 確定v5には下記v2同様に status、importable、conflicts、pointCount、gameTransitions、contactNotes を付ける。通常のノーアドだけが確認済み例外移行を扱う。既存試合の訂正は同一IDで revision を増やす。機械可読な全設定は scripts/rules.json にある。
- Match Studio 02 での2名詳細記録は、base.json の config.recording に mode、games、上記条件、元の matchId と source を明記し、同じ内容を recording.json として保存する。既存の lead、deuceRule、tiebreakTarget、tiebreakLead と突合する。旧構成ではTB未到達とTBなしを区別できないため、実際の設定を確認する。区切りと終了を確認後に次で変換する。保留、除外、矛盾、異なる版・ゲーム境界があれば元映像と照合する。

```powershell
.\skills\playnsight-setup\scripts\setup.cmd run python3 skills/playnsight-video/scripts/studio.py base.json answer.json recording.json playnsight-v5.json
.\skills\playnsight-setup\scripts\setup.cmd run python3 skills/playnsight-import/scripts/prepare.py playnsight-v5.json --self 1 --env dev
```

以下の旧版の固定条件はそれぞれの版に限る。旧データの設定を推測して変更しない。

## QR容量を超える場合の .playnsight v1

- 判定は試合の全点検証後に行う。240点以内かつURLが1900文字以内なら従来のPNGとリンク、それ以外は1試合1ファイル。破損、未確認、ルール不一致、QR画像の作成エラーを容量超過として扱わない。
- 検査のみなら出力先を付けず、結果の transport（qr / file）を確認。発行時は下記と同じ --out / --link を付ける。file なら --out（なければ --link）の拡張子を .playnsight に変えて保存。既存ファイルは上書きしない。match.py qr / finish --qr では 登録用/match.playnsight と案内HTMLを作る。
- iOS TestFlight 1.3.6（28）はファイルv1対応の内部テスト専用。一般配信は未確認。prod はファイル対応確認後のみ --target-file-version 1 を加える。--target-version 4 だけではファイルを発行しない。未対応端末向けに別形式へ設定を変更しない。
- 端末の「Playnsightで開く」または設定の「解析した試合のファイルを開く」を使う。登録先、本人の位置、選手、試合条件、得点、8桁の照合コードを確認して非公開で保存する。選手別の転送でも容量超過時は選手用ファイルになる。受取人以外への公開禁止。
- 先頭行は PLAYNSIGHT/1、対象環境のスキーム、内部形式（v1〜v4、player-v2〜v4）を半角空白で区切りLFで終える。続く行は先頭行と本体のSHA-256（小文字16進64桁、LF終端）。本体はQRでBase64化する前の同じ試合バイト列。破損検出用で、本人確認や暗号化の機能はない。試合ID、revision、役割、全得点を保持。ファイル全体は262144バイトまで、1〜4096点。これを超える場合は発行・取込を止める。

## 生成手順（2名の例）

「自分は記録者で、両プレイヤーは別人」なら `--observer` を使う。両選手とも本人の枠に置かない。本人が出場した場合だけ `--self 1` または `--self 2` を使う。通常版・TestFlight は prod、開発版は dev。生成されるQRの版に対応するビルドが必要。

```powershell
$TOOL="$SK/scripts/prepare.py"  # SK は同梱の playnsight-import の絶対パス
.\skills\playnsight-setup\scripts\setup.cmd run python3 "$TOOL" "$JSON" --observer --env dev
.\skills\playnsight-setup\scripts\setup.cmd run python3 "$TOOL" "$JSON" --observer --env dev --out "$DIR/match.png" --link "$DIR/match.txt"
```

最初のコマンドは検査のみ。出力された選手順・日時・全セット・TB点数・総得点・選手別内訳・例外を同じ確定版と照合する。合致してから未使用の出力先にPNGとテキストを一緒に作成する。本人に8桁の照合コードと両ファイルを渡す。生成はオフラインで完了し、アプリには登録されない。

## 入力（v1/v2、v3の共通部分）

解析の版番号とバックアップ形式の番号は独立。確定版から作業先に専用のJSONを組み立てる。既存の本人出場用v5の1セット先取・時間制は従来どおり v1 で出力できる。記録者、2ゲーム差、複数セット先取、例外、修正版のいずれかを使う場合は以下の v5 拡張を使う。

- ルートに `version: 5`、`status: "confirmed"`、`importable: true`、`conflicts: []`、`matches: [試合1件]`。任意の `owner_is_participant` は記録者なら false。未解決の採点、要確認、矛盾が一つでも残る場合は確定しない。解析下書きのフラグを機械的に書き換えない。レビュー履歴は原本側に残す。
- 試合は安定した `id`（英数字、ハイフン、下線で1〜96文字）、整数 `revision`（初版1）、`p1_id, p2_id`（異なる試合内ID、同じ文字種で1〜16文字）、`p1_name, p2_name, first_server_id` を含む。コートチェンジでも順序を維持する。アカウントID、人物ID、動画、元ファイルのパスは不要。
- `started_at, completed_at` はローカルのISO日時（例 `2025-04-01T09:30:00.000`）。記録者で日時不明なら両方 null。ファイル名、タイトル、作成日時で埋めない。
- `match_format: "singles2"`、`input_mode: "detailed"`、`scoring_format: "setMatch"`、`manual_end: false`、`imported_read_only: false`、`deuce_rule: "noAd"`、`final_set_format: "normal"`。最終セットも同じ方式。未確定なら確認する。
- `games_per_set` は4または6。`win_by_two: true` なら2ゲーム差で、規定ゲーム数同士でTB。false なら先取で規定数の一つ手前でTB。`tiebreak: true, tb_points: 7, tb_win_by_two: true`。通常は `session_mode: "firstToSets", end_reason: "normal"`、`sets_to_win` は1、2、3。3セットマッチなら2。時間制は `"timedSetSession", "timeLimit", 1`。
- `pointCount` と全観測点の `points`、`gameTransitions`、`contactNotes` を試合に含める。例外・注記なしは各々空配列。任意で `sets`（各セットのゲーム数ペアの配列）、`totals`（両者の総得点）、`stats`（選手順で w,u,f,p,l,s,d の各本数を含む辞書2個）を渡すと照合する。
- 各点は `pt`（通算1始まり）、`server, receiver`（試合内ID）、`scorer`（サーバー得点 s、レシーバー得点 r）、`service`（1/2）、`rally`（有効サービスからの打数）、`dp`（通常ゲーム40–40のみ true）、`score_type`、`win_shot_type, error_type, ue_reason, course`（空欄は空文字）。得点者と最終打者を区別する。w ウィナー、s エース、l ラッキーは得点側、u 通常ミス、f 強制、p プレッシャー、d DF は失点側に集計。DFは2nd、0打、レシーバー得点。エースは1打。f/p は得点側と失点側の両球種を保持できる。コード一覧は prepare.py 冒頭を参照。
- `gameTransitions` は通常ゲームを早く終えた場合や終了条件を越えて続行した場合に、確認済みの実際の最終点を昇順に指定する。例 `{"set":1,"game":1,"after_pt":4,"awarded_to":"a","observed_points":[3,1],"basis":"userReported","confirmed":true}`。セット・ゲームは1始まり、after_pt は通算、点数はそのゲームだけをP1、P2順で数える。取得者は最終点の得点者と独立。理由は推測しない。通常終了点、TB、重複、未確認、点数不一致は不可。点を補わず、後続サーバーと全セットを再検査する。
- `contactNotes` は採点上の打数と映像上の接触候補数が異なる場合の確認済み注記。例 `{"pt":1,"candidates":2,"confirmed":true}`。採点打数は points から取得。候補を有効打として追加しない。
- 旧QRの上限は240点、打数と接触候補数は255、URLは1900文字。超過時は省略や分割をしない。

## QR v3：セミアド・独立タイブレーク

v3 対応版のアプリと生成スクリプトを使う。上記の v5 拡張（確認状態、全点数、例外・注記一覧を含む）が本人出場でも必須。以下で指定した項目だけを読み替える。`gameTransitions: []` 必須。採点例外がある場合は消さず発行を止める。`contactNotes` は従来どおり。設定から v3 を自動選択し、ノーアドの通常セットは既存の v1/v2 のまま。

- **セミアド**：`deuce_rule: "semiAd"`。通常セットの他の設定は同じ。最初の40–40は `dp: false`。アドバンテージを取った側が続けて取ればゲーム終了。失って再びデュースに戻ったときだけ、次の1点が `dp: true`。各ゲームでリセットする。
- **独立TB**：本戦と別の試合として本人が確認した区間だけを、別ID・別JSONにする。通常セット内のTBや最終セットを切り離さない。最初のサーバーと全点の順を保ち、`pt` は1始まり、`dp: false`。1点後、以降2点ごとにサーバーを替える。本戦と開始日時が同じだと別IDでも重複になる。本人出場では実際の開始・終了日時を確認し、時刻を仮置きしない。
- `scoring_format: "tiebreakOnly", session_mode: "tiebreakOnly", deuce_rule: "noAd", games_per_set: 6, sets_to_win: 1, win_by_two: true, tiebreak: true`。`tb_at` は指定しない。`tb_points` は7または10、`tb_win_by_two` は2点差なら true、先取なら false。`manual_end: false, end_reason: "normal"` の場合は規定の決着点まで過不足なく必要。照合する得点は `totals` と `tiebreaks`（出力のセット番号1）で、ゲーム数の `sets` は空配列。
- **独立TBの手動終了**：未完の記録を自動変換しない。途中で終了した事実とその時点の得点を本人が明示確認した場合のみ、試合内に `manual_end: true, manualEndConfirmed: true, end_reason: "legacyManual", tb_points: 7` を指定。7はアプリの手動設定の既定値で、自動決着には使わない。手入力と同じく終了時に得点の多い選手が勝ち、同点は引き分け（例：6–4なら6点の選手の勝ち）。7点まで補完せず、全点の確認は別途必要。QRは勝敗や公認のルールを追加しない。

パスは `/v3/{SHA-256先頭16桁}`。v2ヘッダーの末尾に `deuce_rule, scoring_format, tb_points, tb_win_by_two, manual_end` を順に追加した全22要素。各点4バイトは同じ。確認用の `manualEndConfirmed` はリンクに含めない。アプリから選手へ渡す場合は `/player-v3/`。

## QR v2 と更新

パスは `/v2/{SHA-256先頭16桁}`。フラグメントはパディングなしBase64URL。中身は次のUTF-8 JSON配列、LF、v1と同じ各点4バイト。添字は0始まり。照合値は破損検査用。

```text
[id,p1_id,p2_id,p1_name,p2_name,started_at,completed_at,games_per_set,timed,firstServerIndex,selfIndexOrNull,sets_to_win,win_by_two,pointCount,transitions,contacts,revision]
transitions = [[set,game,after_pt,awardedSlot,p1Points,p2Points], ...]
contacts = [[pt,rally,candidates], ...]
```

記録者なら selfIndexOrNull は null。所有者は保存時のログインアカウント。プレイヤーは各枠で選択し、同名でも自動決定しない。登録後は履歴の鉛筆で選手を変更できる。採点修正は元の確定版から同じ試合ID・選手順・役割を維持して revision を上げ、再検査して新しいQRを作る。同期済みの端末で旧版と新版を確認し「修正版で更新する」を選ぶ。同版・旧版、手動記録、取込情報のない旧アプリの記録、共有に紐づいた試合は上書き不可。保存結果が不明なら再同期を先に行う。
