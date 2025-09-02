# ベースイメージ
FROM node:18

# 作業ディレクトリ作成
WORKDIR /var/www/html/app

# 依存関係をインストール
COPY ./package.json ./package-lock.json ./
RUN npm ci

