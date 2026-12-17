"""Smoke test end-to-end terhadap stack Docker Compose yang sedang berjalan.

Menguji REST/gRPC, RabbitMQ, Kafka, pause/resume worker, dedup, kontrak invalid,
restart persistence, dan Kafka replay memakai broker nyata. Hanya stdlib Python.

Pemakaian (dari root repo, stack default sudah jalan):
    python3 scripts/smoke.py

Untuk project Compose lain:
    COMPOSE_PROJECT=eai-fresh-clone python3 scripts/smoke.py
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_A = os.environ.get("A_URL", "http://localhost:8000")
BASE_B = os.environ.get("B_URL", "http://localhost:8001")
CWD = str(Path(__file__).resolve().parents[1])
PROJECT = os.environ.get("COMPOSE_PROJECT")
ENV = dict(os.environ)
ENV["PATH"] = "/Applications/Docker.app/Contents/Resources/bin:" + ENV.get("PATH", "")
RESULTS = []


def check(name, condition, detail=""):
    if not condition:
        raise AssertionError("%s FAILED: %s" % (name, detail))
    RESULTS.append(name)
    print("PASS:", name, ("- " + detail) if detail else "")


def sh(args, timeout=120, check_rc=True):
    proc = subprocess.run(
        args, cwd=CWD, env=ENV, capture_output=True, text=True, timeout=timeout
    )
    if check_rc and proc.returncode != 0:
        raise RuntimeError(
            "command failed: %s\nstdout: %s\nstderr: %s" % (args, proc.stdout, proc.stderr)
        )
    return proc


def compose(*args, **kwargs):
    cmd = ["docker", "compose"]
    if PROJECT:
        cmd += ["-p", PROJECT]
    return sh(cmd + list(args), **kwargs)


def http(method, url, token=None, body=None, headers=None, timeout=15):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            if not raw:
                return resp.status, None
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = raw
        return exc.code, parsed


def wait_http_ok(url, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status, _ = http("GET", url, timeout=3)
            if status == 200:
                return
        except Exception:
            pass
        time.sleep(1)
    raise AssertionError("timeout waiting for " + url)


def wait_reg_status(reg_id, token_a, target, timeout=30):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        status, body = http("GET", BASE_A + "/api/registrations/" + reg_id, token_a)
        if status == 200:
            last = body
            if body["registration"]["status"] == target:
                return body
        time.sleep(0.5)
    raise AssertionError("timeout waiting %s -> %s (last=%s)" % (reg_id, target, last))


def queue_stats():
    proc = compose("exec", "-T", "rabbitmq", "rabbitmqctl", "list_queues", "name", "messages", "consumers")
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "b.registration.commands":
            return int(parts[1]), int(parts[2])
    raise AssertionError("queue b.registration.commands not found: " + proc.stdout)


def wait_queue(predicate, timeout=20):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = queue_stats()
        if predicate(last):
            return last
        time.sleep(0.5)
    raise AssertionError("timeout waiting queue predicate, last=%s" % (last,))


def sql_json(service, db_path, query, params=()):
    code = (
        "import sqlite3,sys,json; c=sqlite3.connect('/data/%s'); "
        "c.row_factory=sqlite3.Row; "
        "rows=[dict(r) for r in c.execute(sys.argv[1], json.loads(sys.argv[2]))]; "
        "print(json.dumps(rows))" % db_path
    )
    proc = compose("exec", "-T", service, "python", "-c", code, query, json.dumps(list(params)))
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    return json.loads(lines[-1])


def db_counts():
    a = sql_json(
        "a-api",
        "app_a.db",
        "SELECT (SELECT COUNT(*) FROM registrations) AS registrations, "
        "(SELECT COUNT(*) FROM outbox_commands) AS outbox, "
        "(SELECT COUNT(*) FROM processed_events) AS processed_events, "
        "(SELECT COUNT(*) FROM timeline) AS timeline",
    )[0]
    b = sql_json(
        "b-api",
        "app_b.db",
        "SELECT (SELECT COUNT(*) FROM registrations) AS registrations, "
        "(SELECT COUNT(*) FROM inbox_messages) AS inbox, "
        "(SELECT COUNT(*) FROM outbox_events) AS outbox, "
        "(SELECT COUNT(*) FROM failed_messages) AS failed",
    )[0]
    return {"a": a, "b": b}


def main():
    wait_http_ok(BASE_A + "/healthz")
    wait_http_ok(BASE_B + "/healthz")
    wait_queue(lambda stats: stats[1] >= 1)

    # UI same-origin check
    status_index, _ = http("GET", BASE_A + "/")
    check("UI A served (HTTP 200)", status_index == 200)
    status_index_b, _ = http("GET", BASE_B + "/")
    check("UI B served (HTTP 200)", status_index_b == 200)

    # Auth & role guards
    status, _ = http("GET", BASE_B + "/api/queue")
    check("B /api/queue tanpa token -> 401", status == 401)
    status, _ = http("GET", BASE_B + "/v1/sessions")
    check("B /v1/sessions tanpa service token -> 401", status == 401)

    status, body = http("POST", BASE_A + "/api/login", body={"username": "peserta", "password": "peserta123"})
    check("Login peserta A", status == 200, "role=" + str(body.get("role")))
    token_a = body["access_token"]
    status, body = http("POST", BASE_B + "/api/login", body={"username": "operator", "password": "operator123"})
    check("Login operator B", status == 200, "role=" + str(body.get("role")))
    token_b = body["access_token"]

    status, _ = http("GET", BASE_B + "/api/queue", token=token_a)
    check("Token peserta ke endpoint operator -> 403", status == 403)
    status, _ = http("POST", BASE_B + "/api/worker/pause", token=token_a)
    check("Token peserta pause worker -> 403", status == 403)

    # Operator creates workshop, visible in A via REST B
    new_session = {
        "title": "Workshop Fresh Clone",
        "speaker": "Pemateri E2E",
        "room": "Lab E2E",
        "starts_at": "2027-01-10T02:00:00Z",
        "ends_at": "2027-01-10T04:00:00Z",
        "capacity": 5,
    }
    status, body = http("POST", BASE_B + "/api/sessions", token=token_b, body=new_session)
    check("Operator B membuat workshop -> 201", status == 201, "id=" + str(body.get("id")))
    session_id = body["id"]
    status, body = http("GET", BASE_A + "/api/sessions", token=token_a)
    check(
        "Workshop baru tampil di katalog A (REST A->B)",
        status == 200 and any(item["id"] == session_id for item in body["items"]),
    )

    # Happy path
    correlation_id = "e2e-corr-001"
    reg_payload = {
        "session_id": session_id,
        "participant_name": "Peserta E2E",
        "participant_email": "e2e@example.com",
        "seats": 1,
    }
    status, body = http(
        "POST",
        BASE_A + "/api/registrations",
        token=token_a,
        body=reg_payload,
        headers={"X-Correlation-Id": correlation_id},
    )
    check(
        "Submit pendaftaran A -> 202 PENDING",
        status == 202 and body["status"] == "PENDING" and body["correlation_id"] == correlation_id,
        "registration_id=" + str(body.get("transaction_id")),
    )
    reg_id = body["transaction_id"]
    detail = wait_reg_status(reg_id, token_a, "REGISTERED")
    check("Worker B memproses command -> A REGISTERED", detail["registration"]["status"] == "REGISTERED")
    status, queue_body = http("GET", BASE_B + "/api/queue?session_id=" + session_id, token=token_b)
    b_item = [item for item in queue_body["items"] if item["id"] == reg_id]
    check(
        "Registrasi muncul di antrean operator B",
        status == 200 and len(b_item) == 1 and b_item[0]["correlation_id"] == correlation_id,
    )
    status, body = http("POST", BASE_B + "/api/registrations/" + reg_id + "/attend", token=token_b)
    check("Operator B menandai hadir -> 200", status == 200 and body["registration"]["status"] == "ATTENDED")
    detail = wait_reg_status(reg_id, token_a, "ATTENDED")
    timeline_statuses = [row["status"] for row in detail["timeline"]]
    check(
        "Event Kafka mengubah read model A -> ATTENDED",
        "REGISTERED" in timeline_statuses and "ATTENDED" in timeline_statuses,
        "timeline=" + ",".join(timeline_statuses),
    )
    status, b_detail = http("GET", BASE_B + "/api/registrations/" + reg_id, token=token_b)
    check(
        "correlation_id sama di B",
        status == 200 and b_detail["registration"]["correlation_id"] == correlation_id,
    )

    # Kafka events contain the transaction
    proc = compose(
        "exec", "-T", "kafka", "/opt/kafka/bin/kafka-console-consumer.sh",
        "--bootstrap-server", "localhost:9092",
        "--topic", "registration.status.changed",
        "--from-beginning", "--max-messages", "20", "--timeout-ms", "6000",
    )
    events = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except Exception:
                pass
    related = [ev for ev in events if ev.get("transaction_id") == reg_id]
    check(
        "Event Kafka ber-key transaction_id memuat REGISTERED & ATTENDED",
        len(related) >= 2 and any("ATTENDED" in json.dumps(ev) for ev in related),
        "events=%d related=%d" % (len(events), len(related)),
    )

    # Operator rejects a registration -> A gets REJECTED + reason via Kafka
    status, body = http(
        "POST",
        BASE_A + "/api/registrations",
        token=token_a,
        body={
            "session_id": session_id,
            "participant_name": "Peserta Tolak",
            "participant_email": "tolak@example.com",
            "seats": 1,
        },
        headers={"X-Correlation-Id": "e2e-reject-001"},
    )
    check("Transaksi untuk uji penolakan -> 202 PENDING", status == 202)
    reject_reg_id = body["transaction_id"]
    wait_reg_status(reject_reg_id, token_a, "REGISTERED")
    status, body = http(
        "POST",
        BASE_B + "/api/registrations/" + reject_reg_id + "/reject",
        token=token_b,
        body={"reason": "Uji penolakan E2E"},
    )
    check(
        "Operator B menolak pendaftaran -> REJECTED",
        status == 200 and body["registration"]["status"] == "REJECTED",
    )
    detail = wait_reg_status(reject_reg_id, token_a, "REJECTED")
    check(
        "Alasan penolakan + event REJECTED sampai di A",
        detail["registration"]["reason"] == "Uji penolakan E2E"
        and "REJECTED" in [row["status"] for row in detail["timeline"]],
    )

    # B API down: REST + gRPC failure paths
    compose("stop", "b-api")
    time.sleep(1)
    status, body = http("GET", BASE_A + "/api/sessions", token=token_a)
    check(
        "B API mati -> katalog A 503 catalog_unavailable",
        status == 503 and body["detail"]["code"] == "catalog_unavailable",
    )
    status, body = http("POST", BASE_A + "/api/registrations", token=token_a, body=reg_payload)
    check(
        "B API mati -> submit A gagal gRPC (503 capacity_check_unavailable)",
        status == 503
        and body["detail"]["code"] == "capacity_check_unavailable"
        and body["detail"].get("grpc_code") == "UNAVAILABLE",
    )
    compose("start", "b-api")
    wait_http_ok(BASE_B + "/healthz")
    status, body = http("GET", BASE_A + "/api/sessions", token=token_a)
    check("B API hidup lagi -> katalog A pulih", status == 200 and len(body["items"]) > 0)

    # Pause worker B: API B alive, message queued, resume processes
    status, body = http("POST", BASE_B + "/api/worker/pause", token=token_b)
    check("Pause worker B via API operator", status == 200 and body["paused"] is True)
    wait_queue(lambda stats: stats[1] == 0)
    status, _ = http("GET", BASE_A + "/api/sessions", token=token_a)
    check("API B tetap melayani katalog saat worker dijeda", status == 200)
    status, body = http(
        "POST",
        BASE_A + "/api/registrations",
        token=token_a,
        body={
            "session_id": session_id,
            "participant_name": "Peserta Pause",
            "participant_email": "pause@example.com",
            "seats": 1,
        },
        headers={"X-Correlation-Id": "e2e-pause-001"},
    )
    check("Transaksi baru saat worker dijeda -> 202 PENDING", status == 202)
    pause_reg_id = body["transaction_id"]
    stats = wait_queue(lambda value: value[0] >= 1 and value[1] == 0)
    time.sleep(1)
    status, detail = http("GET", BASE_A + "/api/registrations/" + pause_reg_id, token=token_a)
    check(
        "Pesan mengantre di RabbitMQ, A tetap PENDING",
        status == 200 and detail["registration"]["status"] == "PENDING",
        "queue=%s" % (stats,),
    )
    status, body = http("POST", BASE_B + "/api/worker/resume", token=token_b)
    check("Resume worker B", status == 200 and body["paused"] is False)
    detail = wait_reg_status(pause_reg_id, token_a, "REGISTERED")
    stats = wait_queue(lambda value: value[0] == 0 and value[1] == 1)
    check("Setelah resume pesan diproses -> REGISTERED", detail["registration"]["status"] == "REGISTERED")

    # Duplicate command -> one business effect
    proc = compose(
        "exec", "-T", "a-worker", "python", "-m", "app.demo_publish",
        "--mode", "duplicate", "--session-id", "sesi-02",
    )
    dup_info = None
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            dup_info = json.loads(line)
    check("demo_publish duplicate mengirim 2 salinan", dup_info and dup_info["published"] == 2)
    wait_queue(lambda value: value[0] == 0, timeout=25)
    time.sleep(1)
    dup_rows = sql_json(
        "b-api",
        "app_b.db",
        "SELECT COUNT(*) AS n, COALESCE(SUM(seats), 0) AS seats FROM registrations WHERE transaction_id = ?",
        (dup_info["transaction_id"],),
    )[0]
    dup_inbox = sql_json(
        "b-api",
        "app_b.db",
        "SELECT COUNT(*) AS n FROM inbox_messages WHERE message_id = ?",
        (dup_info["message_id"],),
    )[0]
    check(
        "Pesan duplikat: inbox dedup, efek bisnis hanya sekali",
        dup_rows["n"] == 1 and dup_inbox["n"] == 1,
        "registrations=%s inbox=%s" % (dup_rows["n"], dup_inbox["n"]),
    )

    # Invalid contract -> failed_messages, appears through API
    proc = compose(
        "exec", "-T", "a-worker", "python", "-m", "app.demo_publish",
        "--mode", "invalid", "--session-id", "sesi-02",
    )
    inv_info = None
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            inv_info = json.loads(line)
    time.sleep(2)
    status, failed_body = http("GET", BASE_B + "/api/failed", token=token_b)
    matches = [item for item in failed_body["items"] if item.get("message_id") == inv_info["message_id"]]
    check(
        "Kontrak invalid tercatat di failed_messages (alasan schema_version)",
        status == 200 and len(matches) == 1 and "schema_version" in matches[0]["reason"],
        matches[0]["reason"] if matches else "no match",
    )

    # Restart apps, prove persistence
    before = db_counts()
    compose("restart", "a-api", "a-worker", "b-api", "b-worker")
    wait_http_ok(BASE_A + "/healthz")
    wait_http_ok(BASE_B + "/healthz")
    wait_queue(lambda stats: stats[1] >= 1, timeout=40)
    after = db_counts()
    check(
        "Restart aplikasi: data/outbox/inbox/event tetap ada",
        before == after,
        "before=%s after=%s" % (before, after),
    )
    status, body = http(
        "POST",
        BASE_A + "/api/registrations",
        token=token_a,
        body={
            "session_id": session_id,
            "participant_name": "Peserta Restart",
            "participant_email": "restart@example.com",
            "seats": 1,
        },
        headers={"X-Correlation-Id": "e2e-restart-001"},
    )
    check("Transaksi baru setelah restart diterima", status == 202)
    restart_reg_id = body["transaction_id"]
    wait_reg_status(restart_reg_id, token_a, "REGISTERED")
    check("Alur pulih setelah restart -> REGISTERED", True)

    # Kafka replay with new consumer group + separate read model DB
    groups_before = compose(
        "exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh",
        "--bootstrap-server", "localhost:9092", "--list",
    ).stdout
    main_before = compose(
        "exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh",
        "--bootstrap-server", "localhost:9092", "--describe", "--group", "app-a-registration-readmodel",
    ).stdout
    replay_proc = compose(
        "exec", "-T", "-e", "REPLAY_DB_PATH=/data/replay_read_model.db", "a-worker",
        "python", "-m", "app.replay", timeout=90,
    )
    replay_info = None
    for line in replay_proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            replay_info = json.loads(line)
    check(
        "Kafka replay group baru + DB read model terpisah",
        replay_info is not None
        and replay_info["consumer_group"].startswith("demo-replay-")
        and replay_info["events"] > 0
        and replay_info["replay_db"] == "/data/replay_read_model.db",
        json.dumps(replay_info),
    )
    replay_rows = sql_json(
        "a-worker",
        "replay_read_model.db",
        "SELECT COUNT(*) AS n FROM replay_events",
    )[0]
    check("replay_events terisi di DB replay", replay_rows["n"] == replay_info["events"])
    groups_after = compose(
        "exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh",
        "--bootstrap-server", "localhost:9092", "--list",
    ).stdout
    main_after = compose(
        "exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh",
        "--bootstrap-server", "localhost:9092", "--describe", "--group", "app-a-registration-readmodel",
    ).stdout
    check(
        "Grup utama tetap ada dan offset tidak di-reset",
        "app-a-registration-readmodel" in groups_after
        and "app-a-registration-readmodel" in groups_before
        and main_before == main_after,
        "groups=" + ", ".join(line.strip() for line in groups_after.splitlines() if line.strip()),
    )

    print("\nSUMMARY: %d checks passed" % len(RESULTS))
    print(json.dumps({"checks": RESULTS}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("ERROR:", exc)
        sys.exit(1)
