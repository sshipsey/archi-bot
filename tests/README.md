# Tests

Run the normal suite with `venv/Scripts/python -m pytest -W error -q`. Tests marked
`integration` need a real Archipelago server and are skipped unless configured.

## Local-server integration test

`tests/test_integration_local_server.py` runs a real `APWatcher` and `AdminSender` against a
local `MultiServer.py` started with `--server_password testpw`, and releases a manual location
through the real `!admin /send_location` flow.

Setup:

1. Check out Archipelago (with its Python dependencies installed in the interpreter running
   pytest) and note the path.
2. Put the three manual APWorlds in the checkout's `custom_worlds/` and three YAMLs in
   `Players/`, with slot names `Frank_IRL`, `Ship_IRL` and one more. `Ship_IRL`'s game must
   contain location id `187641002`.
3. From the checkout, run `python Generate.py`. Take the resulting `.archipelago` file from
   `output/` (it may be inside the zip).
4. Set the environment and run:

```
set AP_SOURCE_DIR=C:\path\to\Archipelago
set AP_TEST_MULTIDATA=C:\path\to\AP_xxxx.archipelago
venv/Scripts/python -m pytest -m integration -v
```

Without both variables the test is reported as SKIPPED. The server uses port 38999.
