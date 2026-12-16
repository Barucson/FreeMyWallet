"""Application services: glue between the HTTP layer, the database and the engine.

Routes stay thin and the engine stays pure; everything that needs both a
connection and a calculation lives here, one module per subject. Errors meant
for the user are raised as ``InputError`` (bad input, translatable; see
``engine/errors.py``) or ``LookupError`` (missing data).
"""
