"""Demonstrate the CRUD operations on app.interventions through the shared business logic.

    uv run python scripts/interventions_demo.py

Creates an intervention on the lowest-scoring hexagon, reads it back, updates it, checks that an
invalid value is rejected, and deletes it again (so the demo leaves the table as it found it).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pristina_active_travel import interventions  # noqa: E402
from pristina_active_travel.config import load_config  # noqa: E402
from pristina_active_travel.db import connect  # noqa: E402


def show(label, value):
    print(f"\n{label}:")
    print(" ", value)


def main():
    cfg = load_config()
    con = connect(cfg)
    hex_id = con.execute("SELECT hex_id FROM app.hexagons ORDER BY hex_id LIMIT 1").fetchone()[0]
    show("hexagon chosen", hex_id)

    created = interventions.create_intervention(con, {
        "hex_id": hex_id, "title": "Demo: safe crossing near the school",
        "intervention_type": "school_route_upgrade", "estimated_cost_eur": 18000,
        "notes": "created by scripts/interventions_demo.py",
    })
    show("CREATE", created)
    new_id = created["intervention_id"]

    show("READ", interventions.get_intervention(con, new_id))
    show("UPDATE", interventions.update_intervention(con, new_id, {"status": "in_progress", "estimated_cost_eur": 24000}))

    try:
        interventions.update_intervention(con, new_id, {"estimated_cost_eur": -5})
    except ValueError as e:
        show("validation rejects a negative cost", e)
    try:
        interventions.create_intervention(con, {"hex_id": "not-a-hex", "title": "Nowhere", "intervention_type": "other"})
    except ValueError as e:
        show("validation rejects an unknown hexagon", e)

    show("DELETE", interventions.delete_intervention(con, new_id))
    show("READ after delete", interventions.get_intervention(con, new_id))
    con.close()


if __name__ == "__main__":
    main()
