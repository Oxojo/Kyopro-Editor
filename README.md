# Kyopro Editor

[![tests](https://github.com/Oxojo/Kyopro-Editor/actions/workflows/tests.yml/badge.svg)](https://github.com/Oxojo/Kyopro-Editor/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

競技プログラミング（AtCoder / Codeforces など）向けの、**ローカル完結**な C++ 実行エディターです。
フォルダを開いてファイルをタブで切り替えながら、「コードを書く → 保存 → コンパイル → 標準入力を与えて実行 → 結果を見る」を 1 画面・`Ctrl+Enter` 1 回で完結させます。
通常は完全オフラインで動作し、オプションの Git ライブラリ取得時のみネットワークを使用します。

![Kyopro Editor](assets/screenshot.png)

初期設計書（[docs/design.md](docs/design.md)）の MVP 要件（フェーズ 1〜4 のコア部分）を実装し、さらにフォルダツリー・複数タブ・スニペット・Git ライブラリ・PCH 高速化などを追加しています。

## 主な特徴

- **ネイティブデスクトップアプリ**（Python 3 + PySide6 / Qt6）。Web サーバーもブラウザも使いません。
- **フォルダツリー**：フォルダを開くとサイドバーにファイル一覧を表示。クリックでタブに開きます。
- **複数タブ編集**：`.cpp` だけでなく、`input.txt`・`output.txt`・メモ・スクリプトなどのテキストファイルも表示・編集できます。
- **ダーク／ライトテーマ**：既定は参照画像に合わせたダークテーマ。「表示 > テーマ」で切替可能。
- **UI フリーズなし**：コンパイルと実行は `QThread` + `subprocess` で UI スレッドから分離。
- **無限ループ対策**：既定 3000 ms でタイムアウトし、プロセスツリーごと強制終了して `TLE` 判定。
- **手動停止**：`Esc` または実行ボタンでいつでも中断。
- **4 トリガーのオートセーブ**：入力停止 800 ms / ウィンドウ非アクティブ / 実行前 / 終了時。タブごとに独立して保存します。
- **セッション復元**：前回開いていたフォルダ・タブ・アクティブタブ・標準入力を次回起動時に復元。
- **外部変更検知**：VS Code 等で同時に書き換えられた場合、`mtime` の変化で自動保存を一時停止し、再読み込み／上書きを選べます。
- **エディター機能**：行番号、現在行ハイライト、C++ シンタックスハイライト、自動インデント、括弧・クォート補完、コメント切替、ドラッグ＆ドロップでファイルを開く。
- **Coding Ligatures**：Cascadia Code を同梱し、`<=` `>=` `!=` `==` `->` `::` `...` などをリガチャ表示します。設定で ON/OFF できます。
- **タブインデント**：`Enter` / `Tab` はタブ文字でインデントします（表示幅は設定のタブ幅）。設定でスペースインデントに切替可能。
- **リアルタイム構文チェック**：入力が止まると `g++ -fsyntax-only` で解析し、エラーを赤・警告を黄の波線で表示します。波線にマウスを重ねるとエラー内容をツールチップ表示し、ステータスバーの件数をクリックすると次のエラーへジャンプします。
- **スニペット**：`Ctrl+Alt+I` の検索パレット、または `rep` + `Tab` の即時展開。プレースホルダ付きで、`~/.kyopro_editor/snippets.json` にユーザー定義を追加できます。
- **新規ファイルのテンプレート**：現在のコードをテンプレートとして保存でき、新規ファイル作成時や問題インポート時の `main.cpp` に自動で適用されます。`$0` を書いた位置にカーソルを置けます。
- **問題インポート＆サンプル実行**：AtCoder / Codeforces の問題 URL からサンプル入出力・制限時間・メモリ制限を取得し、問題フォルダと `main.cpp` を作成。「サンプルケース」パネルから全ケースを一括実行して `AC` / `WA` / `TLE` / `RE` / `CE` と差分を表示します。
- **ブラウザ連携（自動インポート）**：同梱のブラウザ拡張（`browser-extension/`）が開いている AtCoder / Codeforces の問題ページを `127.0.0.1` のアプリへ自動送信。拡張なしでも、Windows ではブラウザのウィンドウタイトルとローカル履歴から現在の問題を自動検出し、エディターに戻ったときに読み込みます。
- **Git ライブラリ（オプション）**：任意の git リポジトリの `main` ブランチを取得してライブラリ化。ヘッダを検索して `#include` を挿入し、`-I` を実行・構文チェックに自動設定します。既定はオフで、設定から有効化できます。
- **ライブラリビューア**：取得したライブラリのヘッダを別ウィンドウで一覧・検索し、構文ハイライト付きで閲覧できます。
- **PCH による高速コンパイル**：`bits/stdc++.h` の PCH を `-I` で直接ヒットさせ、約 130 ヘッダの再オープンを 1 回に削減。既定の**軽量 PCH**（`<format>`・`<chrono>` 等の重いヘッダを除外）でさらに高速化し、重いヘッダを使うコードでは自動でフル PCH にフォールバックします（初回はバックグラウンドで準備）。
- **コンパイル結果キャッシュ**：同一コード・同一フラグ・依存ヘッダ未変更なら、コンパイル済みバイナリを再利用して実行を即時化します（`-MMD` による依存ヘッダ追跡＋LRU 24 件）。キャッシュヒット時は実行時間欄に「キャッシュ使用」と表示します。
- **高速ビルドプロファイル**：`-O1`（デバッグ情報なし）を追加。サンプル確認は高速ビルド、計測はリリースビルド（`-O2`）、UB 調査はデバッグビルド（ASan/UBSan）とワンクリックで切替可能。
- **Clang 対応**：コンパイラ名・`--version` から Clang を自動判定し、`.pch` と `-fpch-instantiate-templates` を使用します。Windows では `clang++` + `-fuse-ld=lld` が高速です。
- **その他の高速化**：リアルタイム構文チェックも PCH を利用し、実行開始時には競合する構文チェックを自動キャンセル。未変更ファイル・`stdin` の不要な再書き込みも省略します。
- **C++20 ビルド**：`-std=c++20 -O2 -Wall -Wextra` が既定。デバッグビルド（ASan/UBSan）にワンクリックで切替可能。
- **単一 EXE 化**：PyInstaller で `dist/KyoproEditor.exe` を生成できます。

![構文エラーの波線表示](assets/screenshot-lint.png)

![スニペットパレット](assets/screenshot-snippets.png)

![Git ライブラリから挿入](assets/screenshot-libraries.png)

![ライブラリビューア](assets/screenshot-library-viewer.png)

## 必要環境

| 項目 | 内容 |
| :--- | :--- |
| OS | Windows 10/11（macOS / Linux でも動作する構成ですが、主対象は Windows） |
| Python | 3.10 以上（開発・テストは 3.12 で確認） |
| コンパイラ | `g++`（MinGW-w64 / MSYS2 など）に `PATH` が通っていること（`clang++` も利用可） |
| 依存 | `PySide6`（`requirements.txt`） |

> `g++` が見つからない場合、アプリは起動しますが実行時に「コンパイルエラー」ではなく「コマンドが見つかりません」と表示します。

## 起動方法

### GitHub から使う

```powershell
git clone https://github.com/Oxojo/Kyopro-Editor.git
cd Kyopro-Editor
.\run.ps1
```

`pip` でインストールして起動することもできます。

```powershell
python -m pip install .
kyopro-editor
```

### かんたん起動（推奨）

```powershell
.\run.ps1
```

初回は `.venv` を作成し、依存関係をインストールしてから起動します（2 回目以降は即起動）。
ファイルまたはフォルダを引数で渡すこともできます。

```powershell
.\run.ps1 C:\path\to\main.cpp
.\run.ps1 C:\path\to\contest-folder
```

> PowerShell の実行ポリシーでスクリプトが拒否される場合は、
> `powershell -ExecutionPolicy Bypass -File .\run.ps1` で起動してください。

### 手動セットアップ

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python main.py
```

## 使い方

1. `Ctrl+Shift+O` または「📂 フォルダ」で作業フォルダを開きます。
2. 左の **FOLDERS** ツリーからファイルをクリックすると、右のエディターにタブで開きます（`.cpp` 以外のテキストも表示できます）。
3. 右側の **標準入力 (stdin)** にテストケースを貼り付けます。
4. C++ のタブを選んで `Ctrl+Enter`、あるいは **▶ コンパイル＆実行** を押します。
   - `input.txt` などを見ているときに実行すると、直近に使った C++ タブが自動的に対象になります（ボタンのツールチップに対象ファイルを表示）。
5. **標準出力** に結果、**ステータス** に `正常終了 / Exit: 0`・`CE`・`RE`・`TLE` と実行時間が表示されます。
6. 実行中に `Esc` を押すとプロセスを強制停止します。

編集中は 700 ms 入力が止まるたびに構文チェックが走ります。赤い波線がエラー、黄色い波線が警告です。波線にマウスを重ねるとエラー内容がツールチップで表示されます。ステータスバー右下の「✖ 2 エラー」をクリックすると、次のエラー位置へカーソルが移動します。

スニペットは `Ctrl+Alt+I` の検索パレットから挿入できます。`rep` などのプレフィックスを入力して `Tab` を押すと即時展開します（一致しない場合は通常のタブ）。プレースホルダ `${1:n}` の最初の箇所が選択された状態で挿入されます。

### 内蔵スニペット

| プレフィックス | 内容 |
| :--- | :--- |
| `rep` | `for (int i = 0; i < n; ++i)` のループ |
| `repi` | `n-1` から `0` への逆順ループ |
| `all` | `#define all(x) (x).begin(), (x).end()` |
| `chmin` / `chmax` | 最小化・最大化ユーティリティ |
| `io` | `sync_with_stdio` / `cin.tie` の定型 |
| `modpow` | 繰り返し二乗法 |
| `printv` | 配列を空白区切りで出力 |
| `yesno` | 条件に応じて `Yes` / `No` を出力 |

### ユーザー定義スニペット

「編集 > スニペット設定を開く (snippets.json)」で `~/.kyopro_editor/snippets.json` を開き、次の形式で追記します。

```json
[
  {
    "prefix": "myrep",
    "name": "自分のループ",
    "description": "0 から n-1",
    "body": "for (int i = 0; i < ${1:n}; ++i) {\n\t$0\n}"
  }
]
```

- `${1:default}` はデフォルト値付きプレースホルダです（最初の 1 か所が選択されます）。`$0` は最終カーソル位置です。
- 同じ `prefix` のユーザー定義は組み込みスニペットを上書きします。
- 保存すると自動的に再読み込みされます。

### 新規ファイルのテンプレート

新規ファイル（`Ctrl+N` / 「新規ファイル」）や問題インポートで作成される `main.cpp` は、保存したテンプレートの内容から始まります。

- **現在の内容をテンプレートとして保存**: 「編集 > テンプレート > 現在の内容を新規ファイルのテンプレートとして保存」を実行すると、アクティブなタブの内容が `~/.kyopro_editor/template.cpp` に保存されます。
- **テンプレートファイルを開く**: 「編集 > テンプレート > テンプレートファイルを開く (template.cpp)」でテンプレート自体をタブで開いて編集・保存できます（ファイルがなければ既定テンプレートで作成されます）。
- **テンプレートを既定に戻す**: 保存したテンプレートを組み込みの既定テンプレートに戻します。
- **カーソル位置の指定**: テンプレート内に `$0` を書くと、新規ファイル作成時に `$0` は削除され、その位置にカーソルが置かれます。`$0` がない場合は、既定テンプレートの `int main()` 内の空行（またはテンプレート末尾）にカーソルが置かれます。

```cpp
#include <bits/stdc++.h>
using namespace std;

int main() {
	ios::sync_with_stdio(false);
	cin.tie(nullptr);

	$0
}
```

### 問題のインポートとサンプル実行

AtCoder / Codeforces の問題ページからサンプルケースを取得して、ローカルでまとめてテストできます。

#### 方法 1: URL からインポート

1. 「問題 > 問題を URL からインポート...」（`Ctrl+Alt+P`）を実行します。
2. 次のような URL を貼り付けます。
   - AtCoder: `https://atcoder.jp/contests/abc086/tasks/abc086_a`
   - Codeforces: `https://codeforces.com/problemset/problem/4/A`（`/contest/4/problem/A` 形式も可）
3. `~/.kyopro_editor/problems/<platform>/<slug>/` に `main.cpp` と `.kyopro_tests.json` が作成され、フォルダが開きます（既存の `main.cpp` は上書きしません）。
4. 右パネルの「サンプルケース」で **すべて実行** を押すと、各ケースの判定（`AC` / `WA` / `TLE` / `RE` / `CE`）と実行時間が表示されます。行を選ぶと、入力・期待出力・実際の出力・差分を確認できます。
   - コンパイルは 1 回だけ行い、生成バイナリを全ケースで使い回します。
   - 出力比較は AtCoder / Codeforces の標準チェッカーと同じく、空白（スペース・タブ・改行）を区切りとしたトークン単位で行います。たとえば期待出力が `1 2` で、実際の出力が `1\n2` でも AC になります。
   - 問題文に誤差許容（例: 「絶対誤差または相対誤差が `10^{-6}` 以下」）の指定がある場合は、数値トークンを許容誤差内で比較します（絶対誤差 `|actual - expected| <= eps`、相対誤差 `|actual - expected| <= eps * max(1, |expected|)` のいずれかを満たせば AC）。許容誤差は問題ヘッダにも表示されます。
   - 制限時間が取得できた場合は、その値をタイムアウトに使います。
   - 開催中のコンテストでも、公開されている問題ページであれば取得できます。Codeforces は開催中の `/contest/<id>/problem/<index>` 形式にも自動でフォールバックします。AtCoder Daily Training のように過去の ABC 問題を再利用するコンテストでは、元のコンテスト（例: `abc319`）のタスクページへ自動でフォールバックします。コンテスト開始前や、元ページも非公開のログイン必須ページは取得できません（ブラウザ拡張経由ならログイン中のページを取得できます）。

#### 方法 2: ブラウザ拡張で自動インポート

1. Chrome / Edge で `chrome://extensions`（Edge は `edge://extensions`）を開き、デベロッパーモードを ON にします。
2. **パッケージ化されていない拡張機能を読み込む** から `browser-extension/` フォルダを選択します（リリースページの `kyopro-editor-extension.zip` を展開して使うこともできます）。
3. Kyopro Editor を起動した状態で AtCoder / Codeforces の問題ページを開くか、そのタブに切り替えると、URL が自動で送信されて問題が読み込まれます。
   - 拡張は**ブラウザで表示中のページ HTML を、ログイン済みのブラウザセッションのまま**取得してアプリへ送ります。そのため、ログインが必要なページでも、ブラウザで閲覧できていれば取り込めます（Cookie のコピペや保存は不要です）。
   - 拡張が未導入の場合や、URL だけが送られた場合は、アプリがサーバー側で公開ページを取得します。
   - 拡張のポップアップから手動送信、自動送信の ON/OFF、待受ポートの変更ができます（既定 `17345`）。
   - アプリ側の待受ポートは「設定 > 問題インポート（ブラウザ拡張）」で変更できます。
   - 受信サーバーは `127.0.0.1` のみにバインドし、AtCoder / Codeforces の問題 URL 以外は拒否します。
   - 拡張を更新した場合は `chrome://extensions` で拡張の再読み込み（更新）を行ってください。

#### ログインが必要なページを環境変数の Cookie で取得する

ブラウザ拡張を使わずに URL インポートでログイン必須ページ（AtCoder の開催中コンテストなど）を取得したい場合は、環境変数でセッション Cookie を渡せます。

```powershell
# PowerShell の例（AtCoder）
$env:KYOPRO_EDITOR_ATCODER_COOKIE = "REVEL_SESSION=..."
.\dist\KyoproEditor.exe

# Codeforces の場合
$env:KYOPRO_EDITOR_CODEFORCES_COOKIE = "JSESSIONID=...; cf_clearance=..."
.\dist\KyoproEditor.exe
```

または Cookie 文字列を書いたファイルのパスを指定することもできます。

```powershell
$env:KYOPRO_EDITOR_ATCODER_COOKIE_FILE = "$HOME\.kyopro_editor\atcoder_cookie.txt"
$env:KYOPRO_EDITOR_CODEFORCES_COOKIE_FILE = "$HOME\.kyopro_editor\codeforces_cookie.txt"
```

- 値は `Cookie:` ヘッダーと同等です（`Cookie:` の接頭辞が付いていても外して使われます）。ブラウザの DevTools → Network で問題ページのリクエストヘッダー `Cookie` をコピーするか、Application → Cookies → `https://atcoder.jp` の `REVEL_SESSION` の値を設定してください（AtCoder は `REVEL_SESSION=` のない値だけでも受け付けます）。
- **開催中の AtCoder コンテスト（ABC など）の問題は、未ログインの URL 取得では 404 になります。** その場合はブラウザ拡張（方法 2）でページを送るか、上記の Cookie を設定してアプリを再起動してください。
- 環境変数を設定したシェルから起動したアプリにのみ有効です。ショートカットから起動している場合は、いったんアプリを終了し、PowerShell で環境変数を設定してから `.\dist\KyoproEditor.exe` を起動するか、ユーザー環境変数に設定して再起動してください。
- 取得に失敗したときのエラーメッセージに「Cookie は送信しました」と出る場合は Cookie は認識されています（期限切れ・値の誤り・コンテスト未参加などを確認してください）。何も出ない場合は環境変数がアプリに渡っていません。
- Cookie は **設定したホスト（AtCoder なら atcoder.jp、Codeforces なら codeforces.com）へのリクエストにだけ** 送信されます。アプリが保存したりログに出力したりすることはありません。
- セッション Cookie はログイン資格情報そのものです。他人と共有せず、漏洩した場合はブラウザでログアウトして再ログインしてください。有効期限が切れた場合は取り直してください。
- ブラウザ拡張（方法 2）を使う場合は Cookie をコピーする必要はありません（拡張がブラウザのセッションをそのまま利用します）。

#### 方法 3: 拡張なしの自動検出（Windows）

- アプリは 1.2 秒ごとにフォアグラウンドのブラウザを確認し、ウィンドウタイトルとブラウザのローカル履歴（Chrome / Edge / Brave / Vivaldi / Opera / Firefox）から現在の問題 URL を特定します。
- エディターに戻ると、検出した問題を自動でインポートします。
- 履歴はローカルで読み取り専用として扱い、AtCoder / Codeforces の問題 URL の検索にのみ使用します。設定 > 問題インポート で OFF にできます。
- ブラウザの履歴はタブ切り替えだけでは更新されないことがあるため、確実に自動連携したい場合は拡張機能（方法 2）を使ってください。
- 拡張なしの自動検出は URL のみを送るため、ログインが必要なページの取得には対応しません（拡張機能を使うと取得できます）。

### Git ライブラリ（オプション）

既定ではオフです。「設定 > Git ライブラリ」の「Git リポジトリをライブラリとして参照する」を有効にすると、「ライブラリ」メニューが表示されます。

1. 「ライブラリ > ライブラリを追加...」でリポジトリ URL（またはローカルパス）とブランチ（既定 `main`）を指定します。
2. 取得後、「ライブラリから挿入...」（`Ctrl+Alt+L`）でヘッダを検索して選択します。
3. 既存の `#include` 群の下に include 行が挿入され、`-I` が実行・リアルタイム構文チェックの両方に自動設定されます。
4. 「ライブラリを閲覧...」で別ウィンドウのビューアを開き、ヘッダを一覧・検索・閲覧できます。ビューアからも include 挿入やタブでのオープンが可能です。
5. 「ライブラリを更新」で `main` の最新へ更新します（`git fetch` + `reset --hard`）。

- 取得先は `~/.kyopro_editor/libraries/<名前>` です。
- include ディレクトリは `include` / `library` / リポジトリ直下を自動判定します（追加時に指定も可能）。
- 追加・更新時のみネットワークを使用します。一度取得すればオフラインで利用できます。
- `git` が `PATH` に通っている必要があります。
- 「ライブラリを管理...」から追加・更新・削除・フォルダを開く操作ができます。

```text
リポジトリ例:
  https://github.com/Oxojo/cp-library.git  (main, include: library)
→ ヘッダ例: cp-library — structure/FenwickTree.hpp
→ 挿入例:   #include <structure/FenwickTree.hpp>
→ g++ へ:   -I ~/.kyopro_editor/libraries/cp-library/library
```

### コンパイル速度（PCH・キャッシュ）

`bits/stdc++.h` を含むファイルでは、初回に PCH（プリコンパイルヘッダ）をバックグラウンドで生成し、以降のコンパイルで再利用します。PCH は `<pch>/.../bits/stdc++.h.gch` に置き、`-I` で直接ヒットさせます（Clang では `.pch`）。

手元環境（Windows / MinGW-w64 GCC 15.2、`-O2`）での実測:

| 構成 | コンパイル時間 |
| :--- | ---: |
| PCH なし | 約 5.0 秒 |
| フル PCH | 約 2.0 秒 |
| **軽量 PCH（既定）** | **約 0.8〜0.9 秒** |
| バイナリキャッシュヒット時 | **0 ms**（実行のみ） |

- C++ ファイルを開いた時点でバックグラウンド準備を開始します。準備が終わる前の実行は通常コンパイル、準備完了後の実行から高速になります。
- **軽量 PCH** は `<format>`・`<chrono>`・`<regex>`・`<filesystem>`・`<ranges>`・`<thread>` などを `bits/stdc++.h` から除いて生成します。ソース内にこれらの識別子がある場合は自動でフル PCH を使い、万一軽量 PCH が原因のエラーになった場合もフル PCH（または PCH なし）で自動リトライします。
- コンパイラのフラグやライブラリの `-I` が変わると、次回に自動で作り直します。PCH キーは `-I`・警告フラグを除外して正規化し、古い PCH は直近 4 セットまで自動削除します。
- **コンパイル結果キャッシュ**：ソース内容・コンパイラ・実効フラグ・依存するローカルヘッダ／Git ライブラリヘッダの `(mtime, size)` が一致する場合、`~/.kyopro_editor/bin/cache` のバイナリを再利用します（LRU 24 件）。stdin を変えて同じコードを何度も実行するサンプル確認が即時になります。
- リアルタイム構文チェック（`-fsyntax-only`）も同じ PCH を使い、`Ctrl+Enter` 実行時は進行中の構文チェックを自動キャンセルします。
- 実行前の保存では、未変更のソースファイルや `stdin` は書き込み（`fsync`）をスキップします。
- 設定 > コンパイラ で「PCH でコンパイルを高速化」「軽量 PCH でさらに高速化」「コンパイル結果をキャッシュ」を個別に ON/OFF できます。
- PCH は `~/.kyopro_editor/pch` に保存されます（100 MB 以上になることがあります。不要なら削除して構いません）。
- **Windows Defender の除外**: `~/.kyopro_editor/bin`・`~/.kyopro_editor/pch` と `g++.exe` / `cc1plus.exe` / `ld.exe`（Clang なら `clang++.exe` / `lld.exe`）をリアルタイムスキャン除外にすると、さらに速くなります。
- **Clang を使う場合**: 設定のコンパイラコマンドを `clang++` にし、フラグに `-fuse-ld=lld` を加えると高速です（MSYS2 CLANG64 など）。PCH は自動で `.pch` + `-fpch-instantiate-templates` に切り替わります。

### ショートカット

| キー | 動作 |
| :--- | :--- |
| `Ctrl+Enter` | 保存 → コンパイル → 実行 |
| `Esc` | 実行中プロセスの強制停止 |
| `Ctrl+S` | 上書き保存（ファイル未指定なら「名前を付けて保存」） |
| `Ctrl+Shift+S` | 名前を付けて保存 |
| `Ctrl+O` | ファイルを開く |
| `Ctrl+Shift+O` | フォルダを開く |
| `Ctrl+N` | 新規ファイル（テンプレートを挿入） |
| `Ctrl+W` | 現在のタブを閉じる |
| `Ctrl+B` | サイドバーの表示切替 |
| `Ctrl+Tab` / `Ctrl+Shift+Tab` | 次のタブ / 前のタブ |
| `Ctrl+/` | 選択行のコメントアウト切替 |
| `Ctrl+Alt+I` | スニペットを挿入（検索パレット） |
| `Ctrl+Alt+P` | 問題を URL からインポート |
| `Ctrl+Alt+L` | ライブラリから `#include` を挿入（要・ライブラリ機能） |
| `Ctrl+Z` / `Ctrl+Y` | 元に戻す / やり直す |
| `Ctrl+ホイール` | 文字サイズの一時変更 |
| `Shift+ホイール` | エディターの横スクロール |

### 保存ステータス

- `● 編集中...`（オレンジ）：デバウンス待機中
- `✓ 自動保存済み (HH:MM:SS)`（緑）：保存完了（未保存ドラフトは「ドラフト保存済み」）
- `⚠ 自動保存一時停止（外部変更あり）`（黄）：外部変更を検知。ツールバーの **再読み込み** / **上書き** で解決します。

### Coding Ligatures（リガチャ）

- **Cascadia Code** をアプリに同梱しており、既定で有効です。`<=` `>=` `!=` `==` `->` `::` `...` `<<` `>>` `&&` `||` などがリガチャ表示されます。
- 設定 > エディター >「コードリガチャを有効にする（Cascadia Code 等）」で ON/OFF できます。
- フォントを変更する場合は、リガチャ対応フォント（Cascadia Code / JetBrains Mono / Fira Code など）を選択してください。
- v1.5 以前の設定でフォントが既定の `Consolas` だった場合は、初回起動時に `Cascadia Code` + リガチャ有効へ自動移行します。
- 同梱フォントは SIL Open Font License 1.1 です（`kyopro_editor/assets/fonts/OFL.txt`）。

## データの保存場所

```
~/.kyopro_editor/
├── config.json               # 設定
├── snippets.json             # ユーザー定義スニペット
├── template.cpp              # 新規ファイル用テンプレート（任意）
├── problems/                 # インポートした問題（<platform>/<slug>/main.cpp + .kyopro_tests.json）
├── libraries/                # Git ライブラリの取得先（オプション）
├── pch/                      # コンパイル高速化用の PCH キャッシュ
├── autosave/
│   ├── unsaved_draft.cpp     # ファイル未指定時の自動退避コード
│   └── last_stdin.txt        # 前回の標準入力
└── bin/
    ├── _temp_runner.exe      # コンパイル済み一時バイナリ
    └── cache/                # コンパイル結果キャッシュ（LRU 24 件）
        ├── <key>.exe
        └── <key>.json        # 依存ヘッダの mtime / size
```

`KYOPRO_EDITOR_HOME` 環境変数でルートディレクトリを変更できます（ポータブル運用・テスト用）。

### config.json

```json
{
  "compiler": {
    "command": "g++",
    "flags": ["-std=c++20", "-O2", "-Wall", "-Wextra"],
    "timeout_ms": 3000,
    "use_pch": true,
    "slim_pch": true,
    "cache_binaries": true
  },
  "autosave": {
    "enabled": true,
    "debounce_ms": 800,
    "save_on_focus_lost": true,
    "restore_last_session": true
  },
  "editor": {
    "font_family": "Cascadia Code",
    "font_size": 14,
    "tab_width": 4,
    "theme": "dark",
    "indent_with_tabs": true,
    "live_lint": true,
    "ligatures": true
  },

  "session": {
    "last_opened_file": "",
    "window_width": 1200,
    "window_height": 800,
    "open_files": [],
    "last_folder": "",
    "draft_open": false,
    "active_file": ""
  },
  "libraries": {
    "enabled": false,
    "items": []
  },
  "problems": {
    "receiver_enabled": true,
    "receiver_port": 17345,
    "browser_detection": true
  }
}
```

「表示」メニューでテーマ（ダーク／ライト）を、「ビルド設定」メニューでビルドプロファイル（リリース `-O2` / 高速 `-O1` / デバッグ ASan+UBSan）・タイムアウト・設定を、「設定」ダイアログでコンパイラ・フラグ・PCH・キャッシュ・オートセーブ・フォント・リガチャ・Git ライブラリ・問題インポート（待受ポート／ブラウザ自動検出）のオン／オフを変更できます。

## テスト

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
```

- `tests/test_runner.py`：コンパイル成功 / `CE` / `RE` / `TLE` / キャンセル / コンパイラ未検出 / 出力上限
- `tests/test_config.py`：既定値・壊れた JSON・型補正・保存と再読み込み
- `tests/test_editor.py`：括弧・クォート補完、タブインデント、コメント切替、行番号幅
- `tests/test_linter.py`：コンパイラ出力の解析、構文エラー・警告の検出、インクルードパス
- `tests/test_snippets.py`：プレースホルダ展開、インデント挿入、ユーザー定義の読み込み、パレット絞り込み、`Tab` 展開
- `tests/test_libraries.py`：include 挿入位置、ヘッダ走査、`-I` フラグ、ローカル git リポジトリの clone / 更新、`main`→`master` フォールバック、ビューアの表示・絞り込み
- `tests/test_runner.py`：コンパイル成功 / `CE` / `RE` / `TLE` / キャンセル / 出力上限 / PCH の生成・再利用

GitHub Actions（Windows）でも同じテストを実行します。`g++` がない環境ではコンパイラ依存のテストだけスキップされます。
- `tests/test_gui.py`：フォルダツリー、複数タブ、リアルタイム構文チェック、ドラフト保存、外部変更ガード、セッション復元、テーマ、実行パイプライン（headless Qt）
- `tests/test_settings.py`：設定ダイアログ、フラグのクォート解釈、ビルドプロファイル切替

## 単一実行ファイル化

```powershell
.\packaging\build.ps1
```

`dist\KyoproEditor.exe` が生成されます。アイコンは `assets/icon.ico`（未生成なら `scripts/make_icon.py` が自動生成）を使用します。
ターミナルを開かず、EXE をダブルクリックするだけで起動できます。

GitHub で `v*` タグを push すると、`.github/workflows/release.yml` が自動で EXE をビルドし、GitHub Release に添付します。

> 単一ファイル版は起動時に一時フォルダへ展開するため、初回起動に数秒かかります。
> ビルド中に `Access denied` が出る場合は、起動中の `KyoproEditor.exe` を終了してから再実行してください。

## トラブルシューティング

| 症状 | 対処 |
| :--- | :--- |
| `run.ps1` が実行できない | `powershell -ExecutionPolicy Bypass -File .\run.ps1` を使う |
| `g++` が見つからない | MinGW-w64 / MSYS2 を導入し、`g++ --version` が通るよう `PATH` を設定 |
| 文字化けする入出力がある | プログラム側で UTF-8 出力を推奨（読み込みは UTF-8 / CP932 を自動判定） |
| ビルドで `Access denied` | 起動中の `KyoproEditor.exe` を終了してから `build.ps1` を再実行 |

## プロジェクト構成

```
main.py                     # エントリーポイント
kyopro_editor/
├── app.py                  # QApplication の生成・起動オプション
├── config.py               # config.json の読み書き（型補正つき）
├── paths.py                # ~/.kyopro_editor 配下のパス解決
├── fsutil.py               # アトミック保存・文字コード判定・mtime スタンプ
├── editor.py               # 行番号・自動インデント・括弧補完・D&D
├── highlighter.py          # C++ シンタックスハイライト（テーマ対応）
├── document.py             # タブ1つ分のドキュメント状態
├── sidebar.py              # フォルダツリー（FOLDERS パネル）
├── snippets.py             # スニペット定義・展開・検索パレット
├── libraries.py            # Git ライブラリの取得・管理・ヘッダ挿入
├── linter.py               # g++ -fsyntax-only によるリアルタイム診断
├── diagnostics.py          # 診断データ
├── runner.py               # コンパイル/実行エンジン（QThread + subprocess + PCH）
├── main_window.py          # レイアウト・タブ・オートセーブ・実行 UI
├── settings_dialog.py      # 設定ダイアログ
├── theme.py                # ダーク／ライトテーマ（QSS + 構文色）
├── fonts.py                # 同梱フォント（Cascadia Code）の読み込み
├── assets/fonts/           # CascadiaCode.ttf と OFL.txt
└── icon.py                 # コードで描くアプリアイコン
packaging/
├── kyopro_editor.spec      # PyInstaller（onefile / windowed）
└── build.ps1
scripts/make_icon.py        # PNG / ICO の生成
docs/design.md              # 初期設計書
.github/workflows/          # CI / GitHub Release
assets/                     # アイコン・スクリーンショット
tests/                      # pytest スイート
LICENSE                     # MIT License
THIRD_PARTY_NOTICES.md      # サードパーティライセンス
pyproject.toml              # pip インストール用メタデータ
CHANGELOG.md
```

## 実装メモ

- **プロセス停止**：Windows では `taskkill /F /T /PID`、POSIX では `killpg(SIGKILL)` を使い、子プロセスも含めて終了させます。
- **実行時間**：プロセス起動から終了までを `time.perf_counter()` で計測。コンパイル時間は別枠で表示します。
- **出力上限**：無限出力によるメモリ枯渇を防ぐため 4 MiB で打ち切り、`OLE（出力過多）` として停止します（設計書の TLE に加えた安全弁）。
- **保存の原子性**：同一ディレクトリに一時ファイルを書いてから `os.replace` するため、書き込み中の強制終了でもファイルが壊れにくくなっています。
- **外部変更の判定**：保存・読み込み時に `(mtime_ns, size)` を記録し、保存直前に比較します。競合時は自動保存を行いません。タブごとに独立して管理します。
- **タブとオートセーブ**：各タブが独立したエディター（アンドゥ履歴・カーソル位置）を持ち、デバウンス／非アクティブ化／実行前／終了時に未保存のタブをまとめて保存します。
- **実行対象**：アクティブなタブが C++ ソースならそれを、そうでなければ直近に使った C++ タブをコンパイルします（未保存の新規タブはドラフトを一時ソースとして使用）。C++ タブが無いときは実行ボタンが無効になります。
- **リアルタイム構文チェック**：入力停止 700 ms 後に `g++ -fsyntax-only -x c++ -` をバックグラウンドで実行します。ソースは stdin で渡すため、未保存の内容や新規タブもチェックできます。結果はタブごとに保持し、エラーは赤・警告は黄の波線で表示します。設定でオフにもできます。
- **タブインデント**：`Enter` の自動インデントと `Tab` キーはタブ文字を挿入します。既存の行がスペースインデントの場合はその先頭空白を引き継ぎます。`tab_width` は表示幅のみに影響します。
- **コンパイル高速化**：`bits/stdc++.h` を含むファイルでは PCH を自動生成・再利用します。C++ ファイルを開いた時点でバックグラウンド準備し、フラグ変更時は自動で作り直します。
- **文字コード**：読み込みは UTF-8 (BOM 可) → CP932 の順で試行。保存は常に UTF-8 / LF です。バイナリと 4 MiB 超のファイルは開きません。

## 今後の拡張（設計書フェーズ 2 以降の未実装分）

- 複数テストケースのタブ管理と `AC` / `WA` の自動判定
- 検索・置換ダイアログ

現状は MVP（単一ケース実行・期待値比較なし）に、フォルダツリー・複数タブ・テーマ切替・スニペット・Git ライブラリ・ライブラリビューア・PCH 高速化・ビルドプロファイル・テンプレート・パッケージ化を加えた構成です。

## コントリビュート

Issue / Pull Request を歓迎しません。メンテナンスの気力がないので......

## ライセンス

本プロジェクトは **MIT License** です。詳細は [LICENSE](LICENSE) を参照してください。

PySide6 / Qt は LGPLv3 で提供されています。再配布時の注意は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) にまとめています。
