"""Measurement scripts — run with ``.venv/bin/python -m scripts.<name>``.

A package rather than loose files so the scripts can import each other and
:mod:`tersio` by name, with no ``sys.path`` juggling at the top of every file.
Nothing in :mod:`tersio` may import from here: these are tools for deciding
things about the application, not part of it.
"""
