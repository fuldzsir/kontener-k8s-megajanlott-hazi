import concurrent.futures
import math
import os
import socket
import time

from flask import Flask, jsonify, request
import requests

app = Flask(__name__)


def is_prime(n: int) -> bool:
    """Return True if n is a prime number."""
    if n < 2:
        return False
    if n == 2:
        return True
    if n % 2 == 0:
        return False
    limit = int(math.isqrt(n)) + 1
    for i in range(3, limit, 2):
        if n % i == 0:
            return False
    return True


def compute_primes_for(duration_seconds: float) -> tuple[int, float]:
    """Count prime numbers continuously for approximately duration_seconds."""
    start = time.perf_counter()
    end = start + duration_seconds
    count = 0
    candidate = 2
    while time.perf_counter() < end:
        if is_prime(candidate):
            count += 1
        candidate += 1
    elapsed = round(time.perf_counter() - start, 2)
    return count, elapsed


@app.route("/api/message", methods=["GET"])
def get_message():
    return jsonify({
        "message": "Hello from Python v2.0!",
        "application": "Kubernetes homework",
    })


@app.route("/api/info", methods=["GET"])
def get_info():
    return jsonify({
        "hostname": socket.gethostname(),
        "version": os.getenv("APP_VERSION", "1.0"),
    })


@app.route("/api/compute", methods=["GET"])
def get_compute():
    raw_seconds = request.args.get("seconds", default="5")
    try:
        seconds = float(raw_seconds)
    except ValueError:
        return jsonify({"error": "Invalid 'seconds' parameter"}), 400

    seconds = max(0.1, min(seconds, 15.0))
    result, elapsed = compute_primes_for(seconds)

    return jsonify({
        "hostname": socket.gethostname(),
        "execution_time": elapsed,
        "calculation": "prime numbers",
        "result": result,
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "healthy"}), 200


def send_single_request(backend_url: str, duration: str) -> str:
    """Send a single /api/compute request and return a short log string."""
    url = f"{backend_url.rstrip('/')}/api/compute"
    try:
        resp = requests.get(url, params={"seconds": duration}, timeout=25)
        return f"status={resp.status_code} body={resp.text.strip()}"
    except Exception as exc:
        return f"error={exc}"


def run_load_generator() -> None:
    """Continuously send concurrent batches of /api/compute requests to the backend."""
    backend_url = os.environ["BACKEND_URL"]
    request_interval = float(os.environ["REQUEST_INTERVAL"])
    compute_duration = os.environ["COMPUTE_DURATION"]
    concurrent_requests = int(os.environ["CONCURRENT_REQUESTS"])

    print(
        f"[load-generator] Starting: BACKEND_URL={backend_url}, "
        f"REQUEST_INTERVAL={request_interval}s, COMPUTE_DURATION={compute_duration}s, "
        f"CONCURRENT_REQUESTS={concurrent_requests}",
        flush=True,
    )

    batch = 0
    while True:
        batch += 1
        print(f"[load-generator] --- Batch #{batch} ---", flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrent_requests) as executor:
            futures = [
                executor.submit(send_single_request, backend_url, compute_duration)
                for _ in range(concurrent_requests)
            ]
            for idx, future in enumerate(concurrent.futures.as_completed(futures), start=1):
                print(f"[load-generator] req {idx}: {future.result()}", flush=True)

        time.sleep(request_interval)


if __name__ == "__main__":
    mode = os.getenv("APP_MODE", "server").strip().lower()
    if mode == "load-generator":
        run_load_generator()
    elif mode == "server":
        app.run(host="0.0.0.0", port=5000, threaded=True)
    else:
        raise ValueError(f"Unsupported APP_MODE: {mode}")
