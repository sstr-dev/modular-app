"""Optional Celery adapters calling domain services.

Register tasks explicitly through app.workers when worker setup is implemented.
Pass serializable payloads; own sessions and async resources within each run.
Define retry and idempotency rules before enabling retries.
"""
