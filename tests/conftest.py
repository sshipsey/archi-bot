import warnings

# Third-party import-time deprecation warnings (fastapi's telemetry module uses a
# deprecated opentelemetry module; starlette's TestClient prefers httpx2 over
# httpx; discord.py imports the stdlib `audioop`, deprecated on Python 3.11+)
# would fail the suite under `-W error`. Import once here with exactly those
# warnings ignored, so later imports hit sys.modules.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message=r"The opentelemetry\._logs module is deprecated",
                            category=DeprecationWarning)
    warnings.filterwarnings("ignore", message=r"Using `httpx` with `starlette\.testclient`")
    warnings.filterwarnings("ignore", message=r"'audioop' is deprecated",
                            category=DeprecationWarning)
    import discord  # noqa: F401
    import fastapi  # noqa: F401
    import starlette.testclient  # noqa: F401
