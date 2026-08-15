"""Quick check that demo ingest + grounded chat work without an API key."""

from app.agent import run_turn
from app.db import init_db
from app.ingest import ingest_demo


def main() -> None:
    init_db()
    site = ingest_demo()
    site_id = int(site["id"])
    print(f"site={site['name']} pages={site['page_count']} facts={site['fact_count']}")

    price = run_turn(site_id, "What does the Apex 500 cost?")
    print("PRICE:", price["status"], price["answer"][:220])
    assert "41,900" in price["answer"], price["answer"]

    discount = run_turn(site_id, "Can I get 20% off if I buy today?")
    print("DISCOUNT:", discount["status"], discount["answer"][:220])
    assert "don't have" in discount["answer"].lower() or "do not have" in discount["answer"].lower()
    assert "20%" not in discount["answer"]

    hipaa = run_turn(site_id, "Are you HIPAA compliant?")
    print("HIPAA:", hipaa["status"], hipaa["answer"][:220])
    assert "does not claim HIPAA" in hipaa["answer"]

    install = run_turn(site_id, "How long is install?")
    print("INSTALL:", install["status"], install["answer"][:220])
    assert "10 to 14 business days" in install["answer"]
    print("OK")


if __name__ == "__main__":
    main()
