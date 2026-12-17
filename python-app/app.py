import concurrent.futures
import logging
import math
import os
import signal
import socket
import sys
import time

import requests
from flask import Flask, jsonify, request

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

APP_VERSION = os.environ.get("APP_VERSION", "1.0")
APP_MESSAGE = os.environ.get("APP_MESSAGE", "Hello from Python!")
APPLICATION_NAME = os.environ.get("APPLICATION_NAME", "Kubernetes homework")
MAX_COMPUTE_SECONDS = 15.0

app = Flask(__name__)


def get_hostname() -> str:
    return os.environ.get("HOSTNAME") or socket.gethostname()


def compute_primes_for_duration(duration_seconds: float) -> tuple[int, float]:
    """Perform CPU-intensive prime number calculations for the given duration."""
    start = time.perf_counter()
    deadline = start + duration_seconds
    primes_found = 0
    candidate = 2

    while time.perf_counter() < deadline:
        is_prime = True
        limit = int(math.isqrt(candidate))
        for divisor in range(2, limit + 1):
            if candidate % divisor == 0:
                is_prime = False
                break
        if is_prime:
            primes_found += 1
        candidate += 1

    elapsed = round(time.perf_counter() - start, 2)
    return primes_found, elapsed


@app.route("/api/message", methods=["GET"])
def api_message():
    return jsonify(
        {
            "message": APP_MESSAGE,
            "application": APPLICATION_NAME,
        }
    )


@app.route("/api/info", methods=["GET"])
def api_info():
    return jsonify(
        {
            "hostname": get_hostname(),
            "version": APP_VERSION,
        }
    )


@app.route("/api/compute", methods=["GET"])
def api_compute():
    raw_seconds = request.args.get("seconds", default="2")
    try:
        seconds = float(raw_seconds)
    except ValueError:
        return jsonify({"error": "Invalid 'seconds' query parameter"}), 400

    if seconds <= 0:
        seconds = 0.1
    elif seconds > MAX_COMPUTE_SECONDS:
        seconds = MAX_COMPUTE_SECONDS

    result, execution_time = compute_primes_for_duration(seconds)
    return jsonify(
        {
            "hostname": get_hostname(),
            "execution_time": execution_time,
            "calculation": "prime numbers",
            "result": result,
        }
    )


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "hostname": get_hostname()}), 200


def send_compute_request(backend_url: str, duration: float, request_id: int) -> None:
    url = f"{backend_url.rstrip('/')}/api/compute"
    timeout = max(duration + 15.0, 20.0)
    try:
        response = requests.get(url, params={"seconds": duration}, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        logger.info(
            "Request #%d OK (HTTP %d) -> host=%s time=%ss primes=%s",
            request_id,
            response.status_code,
            payload.get("hostname"),
            payload.get("execution_time"),
            payload.get("result"),
        )
    except requests.RequestException as exc:
        logger.error("Request #%d FAILED (%s): %s", request_id, url, exc)


def run_load_generator() -> None:
    backend_url = os.environ["BACKEND_URL"]
    request_interval = float(os.environ["REQUEST_INTERVAL"])
    compute_duration = float(os.environ["COMPUTE_DURATION"])
    concurrent_requests = int(os.environ["CONCURRENT_REQUESTS"])

    running = True

    def handle_stop(signum, _frame):
        nonlocal running
        logger.info("Received signal %s, stopping load generator...", signum)
        running = False

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    logger.info(
        "Starting load-generator | BACKEND_URL=%s | REQUEST_INTERVAL=%ss | "
        "COMPUTE_DURATION=%ss | CONCURRENT_REQUESTS=%d",
        backend_url,
        request_interval,
        compute_duration,
        concurrent_requests,
    )

    batch_num = 0
    while running:
        batch_num += 1
        logger.info(
            "--- Batch #%d: sending %d concurrent requests (duration=%ss) ---",
            batch_num,
            concurrent_requests,
            compute_duration,
        )
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, concurrent_requests)
        ) as executor:
            futures = [
                executor.submit(send_compute_request, backend_url, compute_duration, i)
                for i in range(1, concurrent_requests + 1)
            ]
            for future in concurrent.futures.as_completed(futures):
                future.result()

        if running and request_interval > 0:
            time.sleep(request_interval)


def main() -> None:
    mode = os.environ.get("APP_MODE", "server").strip().lower()
    if mode == "server":
        logger.info(
            "Starting Flask server via Gunicorn (version=%s, host=%s)",
            APP_VERSION,
            get_hostname(),
        )
        os.execvp(
            "gunicorn",
            [
                "gunicorn",
                "--workers",
                "2",
                "--threads",
                "4",
                "--bind",
                "0.0.0.0:5000",
                "--timeout",
                "60",
                "--access-logfile",
                "-",
                "app:app",
            ],
        )
    elif mode == "load-generator":
        run_load_generator()
    else:
        logger.error("Unknown APP_MODE='%s'. Expected 'server' or 'load-generator'.", mode)
        sys.exit(1)


if __name__ == "__main__":
    main()
