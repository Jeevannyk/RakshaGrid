# RakshaGrid

**Team Indrath** · Code for INNOVEX '26 · Team ID INX26-00335 · Track PS5 Abhedya: Disaster Resilience

*Not Me, But You. No one left silent.*

RakshaGrid is an offline-first, ward-level flood response hub. It runs on one laptop, talks to people over plain SMS through an Android gateway phone, and works with no internet.

- **Warns** residents by SMS. A person confirms every flood alert.
- **Hears back** from simple replies (1 safe, 2 help, 3 water).
- **Ranks** every household by need, and shows the reason for each rank.
- **Dispatches** the nearest NSS volunteer by SMS, automatically in Critical wards.
- **Treats silence as a signal:** a home that doesn't answer moves up the list, and a silent ward gets a printable visit list.

## Architecture

![RakshaGrid architecture](docs/architecture-diagram.png)

## Stack

Python (FastAPI) and SQLite for the hub, a React dashboard served from the same laptop, an offline OpenStreetMap map, and an Android phone with a SIM as the SMS gateway (connected by USB).

## Run it

1. Copy `config/config.example.json` to `config/local.json` and fill in your gateway details. This file is git-ignored; never commit it.
2. Start the hub: `scripts\run_hub.bat`, then open `http://127.0.0.1:8000/coordinator`.
3. Run the tests: `python -m pytest -q` (from the `backend` folder). They never send a real SMS.

More detail (pages, ranking formula, API, safety rules) will be added in the next commit.
