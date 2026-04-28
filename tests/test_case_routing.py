from datetime import datetime

from app.db.models import Case, CasePhoneLink, IncomingMessage, PhoneNumber


def _payload(message_id: str, from_number: str) -> dict:
    return {
        "whatsapp_message_id": message_id,
        "from_number": from_number,
        "timestamp": datetime.utcnow().isoformat(),
        "media": {"id": "media-x", "mime_type": "audio/mpeg", "duration_sec": 8},
    }


def test_case_routing_known_number_gets_routed(client, db_session):
    case = Case(case_code="CASE-1", display_name="Case One")
    number = PhoneNumber(e164_number="+46711111111", label="Hem")
    db_session.add_all([case, number])
    db_session.commit()

    link = CasePhoneLink(case_id=case.id, phone_number_id=number.id, is_primary=True)
    db_session.add(link)
    db_session.commit()

    res = client.post("/webhooks/whatsapp", json=_payload("wamid-known", "+46711111111"))
    assert res.status_code == 202
    assert res.json()["status"] == "routed"

    saved = db_session.query(IncomingMessage).filter_by(whatsapp_message_id="wamid-known").one()
    assert saved.case_id == case.id


def test_case_routing_unknown_number_is_needs_mapping(client, db_session):
    res = client.post("/webhooks/whatsapp", json=_payload("wamid-unknown", "+46722222222"))
    assert res.status_code == 202
    assert res.json()["status"] == "needs_mapping"

    saved = db_session.query(IncomingMessage).filter_by(whatsapp_message_id="wamid-unknown").one()
    assert saved.status == "needs_mapping"
