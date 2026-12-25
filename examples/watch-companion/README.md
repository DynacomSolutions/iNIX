# watch-companion (INIX-036)

iOS and watchOS companion communication. `CompanionLink` wraps the four WatchConnectivity paths (`sendMessage`, `transferUserInfo`,
`updateApplicationContext`, `transferFile`) around `ShareCore.CompanionMessage`, whose codec has Linux unit tests (`cd ../shared-core && swift test`).
`scripts/watch-companion/build.py` cross-builds it for watchOS and iOS and assembles the companion and independent-companion bundles with `Watch/`.
Build validation only: nothing here shows delivery between a paired iPhone and Watch. See `docs/research/inix-036-watch-companion.md`.
