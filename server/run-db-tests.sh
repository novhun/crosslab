#!/bin/sh
# Runs the server tests on SQLite, PostgreSQL, MariaDB and MySQL at the same time. Needs Docker.
cd "$(dirname "$0")" || exit 1
docker run -d --rm --name crosslab-test-pg -e POSTGRES_PASSWORD=t -e POSTGRES_DB=crosslab -p 127.0.0.1:55432:5432 postgres:17-alpine >/dev/null 2>&1
docker run -d --rm --name crosslab-test-my -e MARIADB_ROOT_PASSWORD=t -e MARIADB_DATABASE=crosslab -p 127.0.0.1:53306:3306 mariadb:11 >/dev/null 2>&1
docker run -d --rm --name crosslab-test-mysql -e MYSQL_ROOT_PASSWORD=t -e MYSQL_DATABASE=crosslab -p 127.0.0.1:53307:3306 mysql:8.4 >/dev/null 2>&1
one() {
  # The first start of a database container takes a while.
  for _ in $(seq 60); do
    [ -z "$2" ] && break
    CROSSLAB_DATABASE_URL="$2" CROSSLAB_DATA_DIR="$(mktemp -d)" .venv/bin/python -c "from app.db import engine; engine.connect()" 2>/dev/null && break
    sleep 1
  done
  out=$(CROSSLAB_DATABASE_URL="$2" .venv/bin/python -m pytest -q 2>&1) && echo "$1: $(echo "$out" | tail -1)" || { echo "$1 FAILED"; echo "$out" | tail -30; }
}
one SQLite "" &
one PostgreSQL "postgresql+psycopg://postgres:t@127.0.0.1:55432/crosslab" &
one MariaDB "mysql+pymysql://root:t@127.0.0.1:53306/crosslab?charset=utf8mb4" &
one MySQL "mysql+pymysql://root:t@127.0.0.1:53307/crosslab?charset=utf8mb4" &
wait
docker stop crosslab-test-pg crosslab-test-my crosslab-test-mysql >/dev/null 2>&1
