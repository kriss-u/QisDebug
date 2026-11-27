"""The SDK-neutral core: session, recorder, run model, run files and redaction.

Nothing in this package imports an SDK, the CLI, the GUI or the MCP server.
``import-linter`` enforces that, and a test imports it with no SDK installed.
"""
