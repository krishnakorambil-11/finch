# Build the engine with a compiler, then copy only the results into the image
# that runs, so the compiler and sources aren't in it.
FROM python:3.14-slim-trixie AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends cmake g++ git ninja-build \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /finch
COPY CMakeLists.txt ./
COPY src src
COPY tests tests
COPY tools tools
COPY server server
RUN cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
        -DLSM_PYTHON=ON -DPython_EXECUTABLE=/usr/local/bin/python \
    && cmake --build build --target finch_engine lsm_tool

FROM python:3.14-slim-trixie
WORKDIR /finch
COPY server/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=build /finch/build/python/ ./
COPY --from=build /finch/build/lsm /usr/local/bin/lsm
COPY server/access.py server/backup.py server/finch_server.py ./

# The server doesn't need root. A new volume starts as a copy of /data, owner
# included, so this user can write to it. Its number is fixed because existing
# volumes belong to it.
RUN useradd --system --no-create-home --uid 999 finch && install -d -o finch -g finch /data
USER finch

ENV FINCH_DATA=/data PYTHONUNBUFFERED=1
# Asks the server itself. Shown by "docker ps" as healthy or unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --start-interval=1s \
    CMD ["python", "-c", "import http.client as h; c = h.HTTPConnection('127.0.0.1', 8765, timeout=4); c.request('GET', '/health'); exit(c.getresponse().status != 200)"]

# 127.0.0.1 in here would mean the container itself, which nothing outside can
# reach. compose.yaml keeps the port private to this computer.
CMD ["python", "finch_server.py", "--host", "0.0.0.0", "--port", "8765"]
