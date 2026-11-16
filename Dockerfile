# Dometria в контейнер — за друга система или за чиста машина:
#   cp .env.example .env    (по желание — ключовете)
#   docker compose up --build
# Сайтът е на http://127.0.0.1:8000. Профилите, плановете и построеното се пазят в томове.
FROM python:3.14-slim-bookworm

# Blender (без екран) иска X и GL библиотеките; curl, xz и unzip — за install.sh
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates xz-utils unzip \
        libgl1 libegl1 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libice6 libx11-6 libxext6 \
        libgomp1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# първо само това, от което зависят пакетите и свалените инструменти — промяна в кода не ги сваля пак
COPY requirements.txt install.sh .env.example ./
COPY tools/get_depth_model.py tools/get_depth_model.py
RUN python -m venv .venv \
    && .venv/bin/python -m pip install --no-cache-dir --quiet --upgrade pip \
    && .venv/bin/python -m pip install --no-cache-dir --quiet -r requirements.txt
RUN ./install.sh

COPY . .
RUN ./install.sh --check

EXPOSE 8000
VOLUME ["/app/var", "/app/out", "/app/products"]
CMD [".venv/bin/python", "server.py", "--host", "0.0.0.0", "--port", "8000", "--no-open"]
