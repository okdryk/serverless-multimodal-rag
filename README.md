# サーバーレスマルチモーダルRAG

## 概要

フォルダ内の複数ファイル（txt、docx、pptx、pdf、excel、md）に含まれる画像も含めた、マルチモーダルな情報検索を実現するサーバーレスRAGです。

![image](image.png)

## 主な特徴

- フォルダアップロードで一括処理可能
- 対応ファイル形式：txt, docx, pptx, pdf, excel, md
- 画像データも解析対象に含むマルチモーダル対応
- チャンキング・埋め込み・検索処理を並列化し高速化
- ベクトルデータベースはFAISSインデックスをS3に保存
- AWS Amplify, Lambda, SQS, DynamoDB, Step Functions, Bedrockで構成
- CDKを使ったインフラ構築・管理
- イベント駆動型で低コスト運用

## 技術詳細

- ファイル解析：Lambda関数で各種ファイルをパース
- チャンキングと埋め込み：Step Functionsで並列実行
- 画像対応：マルチモーダルモデルに画像をテキストで説明させ、テキストを埋め込み
- ベクトル検索：FAISSをS3に保存し高速検索
- RAG：Bedrockを使い生成モデルで回答生成
- イベント駆動：S3イベント → SQS → Lambda連携

## デプロイ方法

### Bedrockのセットアップ

AWSマネジメントコンソールから次の3つのモデル使用を許可してください
- amazon.titan-embed-text-v2:0
- anthropic.claude-3-haiku-20240307-v1:0
- amazon.nova-lite-v1:0

### リポジトリをクローン

```bash
git clone https://github.com/okdryk/serverless-multimodal-rag.git
```

### デプロイ

```bash
cd serverless-multimodal-rag/backend
npm ci
cdk bootstrap # 最初だけ
cdk deploy
```

### フロントエンドアプリのホスト

Amplifyまたはローカルでホストできます

#### Amplifyでホストする場合

1. このリポジトリをフォークします
2. AWSマネジメントコンソールでamplifyを開きます
3. 新しいアプリ作成を選択します
4. GiHubを選択します
5. フォークしたリポジトリを選択します
6. ブランチはmainを選択します
7. モノレポのチェックをします
    - `frontend`と入力します
8. 詳細設定で環境変数を以下の通りに入力します(CDKデプロイ後に出力された値)
    | 変数                     | 値                                                          |
    | ------------------------ | ----------------------------------------------------------- |
    | VITE_REGION              | `ap-northeast-1`                                            |
    | VITE_API_ENDPOINT        | `https://abc.execute-api.ap-northeast-1.amazonaws.com/dev/` |
    | VITE_USER_POOL_ID        | `ap-northeast-1_abc`                                        |
    | VITE_USER_POOL_CLIENT_ID | `abc******xyz`                                              |
9. 設定を保存してデプロイを行います

#### ローカルでホストする場合

`frontend`フォルダに`.env.development`を作成して以下のように記入してください

```txt
VITE_REGION=ap-northeast-1
VITE_API_ENDPOINT=https://abc.execute-api.ap-northeast-1.amazonaws.com/dev/
VITE_USER_POOL_ID=ap-northeast-1_abc
VITE_USER_POOL_CLIENT_ID=abc******xyz
```

`frontend`フォルダで次のコマンドを実行してください

```bash
npm ci
```

次のコマンドを実行して起動します

```bash
npm run dev
```

### ユーザーの作成

1. AWSマネジメントコンソールでCognitoを開いてください
2. CDKが出力したユーザープールを開いてください
3. ユーザー管理 -> ユーザー -> ユーザーを作成
4. 任意のEメールアドレスとパスワードを入力してユーザーを作成します

AmplifyまたはローカルでホストしたURLにアクセスして、作成したユーザーでログインします
