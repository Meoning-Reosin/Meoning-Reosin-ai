# 닉네임 판정 서버 (ACA 내부 앱). 빌드 전에 Blob에서 모델 파일 3개를 models/에 받아 둔다:
#   kor_unsmile_int8_v1.onnx, tokenizer.json, model_meta.json
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py moderation.py ./
COPY models/ /app/models/
ENV MODEL_DIR=/app/models MODEL_FIELDS=nickname
EXPOSE 8100
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8100"]
