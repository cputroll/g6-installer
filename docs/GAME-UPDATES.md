# Independent v2 channels

Pack a completed, clean extracted `Game` directory (or its parent) with `src/pack-game.py --source PATH --out OUTPUT`. The manifest records `Game/...` paths; file bytes and subdirectories are preserved. Staging must be outside the source. Leave the game asset prefix empty: the existing publisher assigns revisioned names. It expects a previous pointer, so bootstrap the initial game channel before using it for updates.

For CNF, unpack the verified upstream runtime separately and point `--source` at the directory containing `bin/larp.exe`. Run the same packer with `--runtime cnf --prefix runtime-cnf-REVISION- --manifest-out OUTPUT/runtime-cnf-manifest-REVISION.json`. Upload those immutable assets and manifest separately to the configured release base; publish `runtime-channel.json` alongside the game pointer **last**. Use the same pointer fields (`version: 1`, integer `revision`, manifest filename, SHA-256 of manifest bytes). Use new asset names for every changed revision. Never point the game publisher at runtime output.

Each runtime holds its own channel state, cache and installed-file manifest under its own install directory. Adding another runtime requires a verified channel, manifest entry point and matching launch adapter.
