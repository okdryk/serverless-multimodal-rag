#!/bin/bash

# パス定義
BASE_DIR="$(pwd)/lambda/file_embedding/chunker"
REQ_FILE="requirements_modules_layer.txt"
ZIP_NAME="chunker_modules_layer.zip"
CONTAINER_WORKDIR="/build"
LAYER_DIR="layer_build"

# クリーンアップ
rm -f "$BASE_DIR/$ZIP_NAME"
rm -rf "$BASE_DIR/$LAYER_DIR"

# Dockerでビルド（Amazon Linux 2 + Python3.11 + pip）
docker run --rm \
  -v "$BASE_DIR":$CONTAINER_WORKDIR \
  -w $CONTAINER_WORKDIR \
  public.ecr.aws/sam/build-python3.11 \
  bash -c "
    mkdir -p $LAYER_DIR/python &&
    pip install -r $REQ_FILE -t $LAYER_DIR/python &&
    cd $LAYER_DIR &&
    zip -r9 ../$ZIP_NAME .
  "

echo "✅ Lambdaレイヤーが作成されました: $BASE_DIR/$ZIP_NAME"
