"""Optional Celery adapters calling domain services.

Register tasks explicitly: call this module's register_tasks() from
app/workers/celery_app.py.
Pass serializable payloads; own sessions and async resources within each run.
Define retry and idempotency rules before enabling retries.
"""
