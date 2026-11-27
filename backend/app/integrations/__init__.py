"""Adapters to external systems (Home Assistant, later Paperless, NetBox, …).

Each integration lives in its own package with its settings section, client
and the capabilities (`contracts.py`) it implements; modules depend on the
capability or import the integration from here, never from another module.
Plan: `.local/plans/integrations.md`.
"""
