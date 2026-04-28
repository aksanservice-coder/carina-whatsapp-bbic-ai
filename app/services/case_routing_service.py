from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CasePhoneLink, PhoneNumber


class CaseRoutingService:
    def resolve_case_id(self, db: Session, e164_number: str) -> tuple[int | None, int | None]:
        phone = db.scalar(select(PhoneNumber).where(PhoneNumber.e164_number == e164_number))
        if not phone:
            return None, None
        link = db.scalar(select(CasePhoneLink).where(CasePhoneLink.phone_number_id == phone.id))
        if not link:
            return None, phone.id
        return link.case_id, phone.id
