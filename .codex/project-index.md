# ArcVPN project index

- Visual style, bot artwork, theme tokens and UI checklist: [ArcVPN design system](../DESIGN.md).

- Bot runtime: `bot/`. [Telegram navigation, messages and compatibility](../docs/design/telegram.md)
- Customer cabinet and Telegram Mini App at `/app` use React + TypeScript. `webapp/src/main.js` selects the entry. `webapp/src/cabinet/index.tsx` mounts `Cabinet.tsx`. See `screens/`, `components/`, `hooks/`, `lib/` and `styles/` for the live cabinet. Shared transport and Telegram integration are in `webapp/src/lib/api.js` and `telegram.js`.
- The public landing stays on Svelte in `webapp/src/Root.svelte` and `webapp/src/views/LandingPage.svelte`. `HomeFlowPreview.svelte` is the earlier cabinet. Vite builds `webapp_dist/` without removing previous hashed assets. Keep `assets/import-incy-v1.js` stable.
- Customer test coverage lives in `webapp/tests/` and `tests/test_cabinet_checkout.py`. Check with `npm run typecheck`, `npm run build` and `npm test` from `webapp/`. Playwright exercises the built entry against intercepted API fixtures. `ARC_CABINET_CHROME=chrome` selects installed Chrome.
- Admin web/API: `subscription_api.py`, `admin_webapp/src/arcvpn/ArcAdminRoot.tsx` (current dedicated React admin); `webapp/src/views/AdminConsole.svelte` remains legacy Svelte.
- Partner cabinet/accounting: `partner_api.py`, `database/db_partners.py`, `admin_webapp/src/arcvpn/ArcPartnerCabinet.tsx`, `admin_webapp/src/arcvpn/ArcPartners.tsx`; operator guide `docs/operations/partner-cabinet.md`.
- Subscription delivery: `subscription_api.py`
- Paid LTE month-long grants/cache: `database/db_lte_addons.py`; base calendar cycles: `database/db_traffic_cycles.py`; panel sync: `bot/services/lte_identity.py`, `bot/services/scheduler.py`.
- Remnawave integration: search `bot/services/` and `scripts/` for `remnawave`
- Tests: `tests/`
- Operations/deploy: `scripts/`, `deploy/systemd/`, systemd service names in `AGENTS.md`
- Roadmaps: `docs/roadmaps/`; operations: `docs/operations/`; research: `docs/research/`; superseded 3x-ui material: `docs/archive/`
- Non-secret server topology: `.codex/server-inventory.toml`
- Local encrypted credentials: `.secrets/server-credentials/` via `scripts/ops/server-vault.ps1`
- Stable history: `AI_CONTEXT.md` (targeted `rg` only)
- Active stage/evidence: `.codex/stages/current.md`
- Node contract: `.codex/references/node-config-contract.md`
- Node/CDN workflow: `.agents/skills/arcvpn-node-ops/`
- Full node onboarding: `.agents/skills/arcvpn-add-node/`; node speed/IP tests: `.agents/skills/arcvpn-benchmark-nodes/`
- Dated active node/CDN route snapshot: `docs/operations/node-topology-current.md` (verify live before writes)
- Owner benchmark method: `docs/operations/server-benchmark-method.md` (Multitest);
  latest results: `docs/operations/multitest-2026-09-29.md`.

- Partner admin-derived UI: shared AdminNavSection/ShellHeader; admin_webapp/src/arcvpn/PartnerNetwork.tsx adapts opaque scoped nodes to existing admin NetworkGraph; backend db_partners.report handles descriptions/cohort conversion/daily series.

- Partner operational views: admin_webapp/src/arcvpn/PartnerContent.tsx; shared PeriodPicker.tsx; admin AcquisitionStats.tsx and database/db_acquisition.py provide exclusive direct/referral/campaign registrations.
- Shared admin/partner heading: admin_webapp/src/components/admin/SectionHeading.tsx, extracted from AdminPayments; partner Marketing menu omits Clients while owned graph/list remains.

- Node tuning lessons and repeatable diagnostic method: `docs/operations/node-tuning-lessons-20261107.md` (read before future node optimization).

- Shareable generic VPN setup guide (no ArcVPN identifiers): `docs/guides/vpn-node-setup-guide.ru.md`.
