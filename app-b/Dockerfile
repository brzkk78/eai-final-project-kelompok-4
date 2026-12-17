FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY app-b/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY contracts /contracts
COPY app-b /app
COPY web-b /web-b
ENV CONTRACTS_DIR=/contracts

RUN python scripts/gen_proto.py

EXPOSE 8001 50051

CMD ["sh", "entrypoint.sh"]
