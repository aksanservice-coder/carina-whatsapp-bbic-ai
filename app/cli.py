from __future__ import annotations

import argparse
from datetime import datetime
from typing import Iterable
from uuid import uuid4

from sqlalchemy import select

from app.core.logging import setup_logging
from app.db.models import Case, CasePhoneLink, Document, IncomingMessage, JobRun, PhoneNumber
from app.db.session import SessionLocal
from app.services.readiness_check import has_failures, run_readiness_check
from app.workers.pipeline import PipelineRunner


def normalize_swedish_phone(phone: str) -> str:
    cleaned = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
    if cleaned.startswith("+46") and cleaned[1:].isdigit():
        return cleaned
    if cleaned.startswith("0046") and cleaned[4:].isdigit():
        return f"+46{cleaned[4:]}"
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    if digits.startswith("0") and len(digits) >= 8:
        return f"+46{digits[1:]}"
    raise ValueError("Ogiltigt telefonnummer. Ange svenskt nummer som 070... eller +467...")


def mask_phone(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    return f"***{digits[-4:]}" if len(digits) >= 4 else "***"


def _get_case_by_code(db, case_code: str) -> Case | None:
    return db.scalar(select(Case).where(Case.case_code == case_code))


def _create_case_row(db, case_code: str, display_name: str, folder_path: str) -> Case:
    case = Case(
        case_code=case_code,
        display_name=display_name,
        sharepoint_folder_path=folder_path,
        is_active=True,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(case)
    db.flush()
    return case


def create_case(case_code: str, display_name: str, folder_path: str) -> int:
    with SessionLocal() as db:
        existing = _get_case_by_code(db, case_code)
        if existing:
            print(f"Case finns redan: {case_code}")
            return 1
        _create_case_row(db, case_code, display_name, folder_path)
        db.commit()
        print(f"Skapade case: {case_code}")
        return 0


def _resolve_active_other_case_links(db, phone_row_id: int, current_case_id: int):
    return db.scalars(
        select(CasePhoneLink)
        .join(Case, Case.id == CasePhoneLink.case_id)
        .where(
            CasePhoneLink.phone_number_id == phone_row_id,
            CasePhoneLink.case_id != current_case_id,
            Case.is_active.is_(True),
        )
    ).all()


def _upsert_phone_link(
    db,
    *,
    case: Case,
    normalized_phone: str,
    label: str,
    confirm_reassign: bool,
) -> tuple[bool, str]:
    phone_row = db.scalar(select(PhoneNumber).where(PhoneNumber.e164_number == normalized_phone))
    if not phone_row:
        phone_row = PhoneNumber(
            e164_number=normalized_phone,
            label=label,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(phone_row)
        db.flush()
    else:
        active_other_links = _resolve_active_other_case_links(db, phone_row.id, case.id)
        if active_other_links and not confirm_reassign:
            active_cases: list[str] = []
            for link in active_other_links:
                linked_case = db.get(Case, link.case_id)
                if linked_case:
                    active_cases.append(linked_case.case_code)
            active_case_list = ", ".join(active_cases) if active_cases else "okant case"
            return (
                False,
                "Numret ar redan kopplat till annat aktivt case "
                f"({active_case_list}). Ingen flytt gjordes. "
                "Anvand --confirm-reassign for explicit flytt.",
            )

        if active_other_links and confirm_reassign:
            for link in active_other_links:
                db.delete(link)

        phone_row.label = label
        phone_row.updated_at = datetime.utcnow()

    link = db.scalar(
        select(CasePhoneLink).where(
            CasePhoneLink.case_id == case.id,
            CasePhoneLink.phone_number_id == phone_row.id,
        )
    )
    if not link:
        db.add(
            CasePhoneLink(
                case_id=case.id,
                phone_number_id=phone_row.id,
                is_primary=False,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
        )
    db.flush()
    return True, ""


def add_phone(case_code: str, phone: str, label: str, confirm_reassign: bool = False) -> int:
    normalized = normalize_swedish_phone(phone)
    with SessionLocal() as db:
        case = _get_case_by_code(db, case_code)
        if not case:
            print(f"Hittade inte case: {case_code}")
            return 1

        ok, message = _upsert_phone_link(
            db,
            case=case,
            normalized_phone=normalized,
            label=label,
            confirm_reassign=confirm_reassign,
        )
        if not ok:
            print(message)
            return 1
        db.commit()
        print(f"Kopplade nummer {mask_phone(normalized)} till case {case_code} med label '{label}'")
        return 0


def list_cases() -> int:
    with SessionLocal() as db:
        rows = db.scalars(select(Case).order_by(Case.case_code.asc())).all()
        if not rows:
            print("Inga case hittades.")
            return 0
        for row in rows:
            print(f"{row.case_code} | {row.display_name} | folder={row.sharepoint_folder_path or '-'}")
        return 0


def list_phones(case_code: str) -> int:
    with SessionLocal() as db:
        case = db.scalar(select(Case).where(Case.case_code == case_code))
        if not case:
            print(f"Hittade inte case: {case_code}")
            return 1
        links = db.scalars(
            select(CasePhoneLink).where(CasePhoneLink.case_id == case.id).order_by(CasePhoneLink.id.asc())
        ).all()
        if not links:
            print(f"Inga telefonnummer kopplade till {case_code}.")
            return 0
        for link in links:
            phone = db.get(PhoneNumber, link.phone_number_id)
            if phone:
                print(f"{mask_phone(phone.e164_number)} | label={phone.label or '-'}")
        return 0


def list_unmapped() -> int:
    with SessionLocal() as db:
        rows = db.scalars(
            select(IncomingMessage)
            .where(IncomingMessage.status == "needs_mapping")
            .order_by(IncomingMessage.id.asc())
        ).all()
        if not rows:
            print("Inga needs_mapping-meddelanden.")
            return 0
        for row in rows:
            print(
                f"id={row.id} | whatsapp_message_id={row.whatsapp_message_id} "
                f"| from={mask_phone(row.from_number)} | status={row.status}"
            )
        return 0


def map_message(message_id: int, case_code: str) -> int:
    with SessionLocal() as db:
        message = db.get(IncomingMessage, message_id)
        if not message:
            print(f"Hittade inte incoming_message id={message_id}")
            return 1
        case = db.scalar(select(Case).where(Case.case_code == case_code))
        if not case:
            print(f"Hittade inte case: {case_code}")
            return 1

        message.case_id = case.id
        phone = db.scalar(select(PhoneNumber).where(PhoneNumber.e164_number == message.from_number))
        if phone:
            message.phone_number_id = phone.id
        message.status = "routed"
        message.updated_at = datetime.utcnow()
        db.flush()

        runner = PipelineRunner()
        runner.run(db, message)
        db.commit()
        print(f"Meddelande {message_id} mappat till case {case_code} och pipeline kor")
        return 0


def demo_run(case_code: str, display_name: str, folder_path: str, phone: str, label: str) -> int:
    normalized = normalize_swedish_phone(phone)
    with SessionLocal() as db:
        case_created = False
        case = _get_case_by_code(db, case_code)
        if not case:
            case = _create_case_row(db, case_code, display_name, folder_path)
            case_created = True
            print(f"Skapade case: {case_code}")
            db.commit()
            db.refresh(case)

        ok, message = _upsert_phone_link(
            db,
            case=case,
            normalized_phone=normalized,
            label=label,
            confirm_reassign=False,
        )
        if not ok:
            if case_created:
                db.commit()
            print(message)
            return 1

        phone_row = db.scalar(select(PhoneNumber).where(PhoneNumber.e164_number == normalized))
        if not phone_row:
            print("Kunde inte hitta telefonnummer efter upsert.")
            return 1

        mock_message = IncomingMessage(
            whatsapp_message_id=f"demo-{uuid4().hex}",
            phone_number_id=phone_row.id,
            case_id=case.id,
            from_number=normalized,
            received_at=datetime.utcnow(),
            media_id=f"demo-media-{uuid4().hex[:8]}",
            media_mime_type="audio/ogg",
            media_duration_sec=10,
            status="routed",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(mock_message)
        db.flush()

        runner = PipelineRunner()
        runner.transcription_service.mock_enabled = True
        runner.run(db, mock_message)
        db.flush()

        created_doc = db.scalar(
            select(Document).where(Document.incoming_message_id == mock_message.id).order_by(Document.id.desc())
        )
        if not created_doc:
            print("Demo kunde inte hitta skapad DOCX.")
            return 1

        db.commit()
        print(f"Demo klar. DOCX sparad: {created_doc.local_docx_path}")
        return 0


def _case_code_for(db, case_id: int | None) -> str:
    if case_id is None:
        return "-"
    case = db.get(Case, case_id)
    return case.case_code if case else "-"


def _label_for(db, phone_number_id: int | None) -> str:
    if phone_number_id is None:
        return "-"
    phone = db.get(PhoneNumber, phone_number_id)
    return phone.label if phone and phone.label else "-"


def list_messages(limit: int = 20) -> int:
    with SessionLocal() as db:
        rows = db.scalars(
            select(IncomingMessage).order_by(IncomingMessage.received_at.desc(), IncomingMessage.id.desc()).limit(limit)
        ).all()
        if not rows:
            print("Inga meddelanden hittades.")
            return 0

        for row in rows:
            print(
                f"id={row.id} | whatsapp_message_id={row.whatsapp_message_id} "
                f"| from={mask_phone(row.from_number)} | case_code={_case_code_for(db, row.case_id)} "
                f"| label={_label_for(db, row.phone_number_id)} | status={row.status} | received_at={row.received_at}"
            )
        return 0


def show_message(message_id: int) -> int:
    with SessionLocal() as db:
        message = db.get(IncomingMessage, message_id)
        if not message:
            print(f"Hittade inte incoming_message id={message_id}")
            return 1

        doc = db.scalar(
            select(Document)
            .where(Document.incoming_message_id == message.id)
            .order_by(Document.created_at.desc(), Document.id.desc())
        )
        jobs = db.scalars(
            select(JobRun).where(JobRun.incoming_message_id == message.id).order_by(JobRun.created_at.asc(), JobRun.id.asc())
        ).all()

        print(f"id={message.id}")
        print(f"whatsapp_message_id={message.whatsapp_message_id}")
        print(f"from={mask_phone(message.from_number)}")
        print(f"case_code={_case_code_for(db, message.case_id)}")
        print(f"label={_label_for(db, message.phone_number_id)}")
        print(f"status={message.status}")
        print(f"received_at={message.received_at}")
        print(f"document_path={doc.local_docx_path if doc else '-'}")
        print("jobs:")
        if jobs:
            for job in jobs:
                print(
                    f"- step={job.step} | status={job.status} | created_at={job.created_at} "
                    f"| error_code={job.error_code or '-'} | error={job.error_message_redacted or '-'}"
                )
        else:
            print("- inga jobb hittades")
        return 0


def list_documents(limit: int = 20) -> int:
    with SessionLocal() as db:
        rows = db.scalars(select(Document).order_by(Document.created_at.desc(), Document.id.desc()).limit(limit)).all()
        if not rows:
            print("Inga dokument hittades.")
            return 0

        for row in rows:
            msg = db.get(IncomingMessage, row.incoming_message_id)
            case_code = _case_code_for(db, msg.case_id) if msg else "-"
            label = _label_for(db, msg.phone_number_id) if msg else "-"
            print(
                f"document_id={row.id} | incoming_message_id={row.incoming_message_id} "
                f"| case_code={case_code} | label={label} | created_at={row.created_at} "
                f"| path={row.local_docx_path}"
            )
        return 0


def latest_document() -> int:
    with SessionLocal() as db:
        row = db.scalar(select(Document).order_by(Document.created_at.desc(), Document.id.desc()))
        if not row:
            print("Inga dokument hittades.")
            return 0
        print(row.local_docx_path)
        return 0


def list_failed_jobs() -> int:
    with SessionLocal() as db:
        rows = db.scalars(
            select(JobRun).where(JobRun.status == "failed").order_by(JobRun.created_at.desc(), JobRun.id.desc())
        ).all()
        if not rows:
            print("Inga felade jobb hittades.")
            return 0
        for row in rows:
            print(
                f"job_id={row.id} | message_id={row.incoming_message_id} | step={row.step} "
                f"| status={row.status} | error_code={row.error_code or '-'} "
                f"| error={row.error_message_redacted or '-'} | created_at={row.created_at}"
            )
        return 0


def readiness_check() -> int:
    results = run_readiness_check(session_factory=SessionLocal)
    for row in results:
        print(f"[{row.level}] {row.name}: {row.message}")

    pass_count = sum(1 for row in results if row.level == "PASS")
    warn_count = sum(1 for row in results if row.level == "WARN")
    fail_count = sum(1 for row in results if row.level == "FAIL")
    print(f"Summary: PASS={pass_count} WARN={warn_count} FAIL={fail_count}")
    return 1 if has_failures(results) else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Admin CLI for case and phone mapping")
    sub = parser.add_subparsers(dest="command", required=True)

    c1 = sub.add_parser("create-case")
    c1.add_argument("--case-code", required=True)
    c1.add_argument("--display-name", required=True)
    c1.add_argument("--folder-path", required=True)

    c2 = sub.add_parser("add-phone")
    c2.add_argument("--case-code", required=True)
    c2.add_argument("--phone", required=True)
    c2.add_argument("--label", required=True)
    c2.add_argument("--confirm-reassign", action="store_true")

    sub.add_parser("list-cases")

    c4 = sub.add_parser("list-phones")
    c4.add_argument("--case-code", required=True)

    sub.add_parser("list-unmapped")

    c6 = sub.add_parser("map-message")
    c6.add_argument("--message-id", required=True, type=int)
    c6.add_argument("--case-code", required=True)

    c7 = sub.add_parser("demo-run")
    c7.add_argument("--case-code", required=True)
    c7.add_argument("--display-name", required=True)
    c7.add_argument("--folder-path", required=True)
    c7.add_argument("--phone", required=True)
    c7.add_argument("--label", required=True)

    sub.add_parser("list-messages")

    c9 = sub.add_parser("show-message")
    c9.add_argument("--message-id", required=True, type=int)

    sub.add_parser("list-documents")
    sub.add_parser("latest-document")
    sub.add_parser("list-failed-jobs")
    sub.add_parser("readiness-check")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    setup_logging("INFO")
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "create-case":
            return create_case(args.case_code, args.display_name, args.folder_path)
        if args.command == "add-phone":
            return add_phone(args.case_code, args.phone, args.label, confirm_reassign=args.confirm_reassign)
        if args.command == "list-cases":
            return list_cases()
        if args.command == "list-phones":
            return list_phones(args.case_code)
        if args.command == "list-unmapped":
            return list_unmapped()
        if args.command == "map-message":
            return map_message(args.message_id, args.case_code)
        if args.command == "demo-run":
            return demo_run(args.case_code, args.display_name, args.folder_path, args.phone, args.label)
        if args.command == "list-messages":
            return list_messages()
        if args.command == "show-message":
            return show_message(args.message_id)
        if args.command == "list-documents":
            return list_documents()
        if args.command == "latest-document":
            return latest_document()
        if args.command == "list-failed-jobs":
            return list_failed_jobs()
        if args.command == "readiness-check":
            return readiness_check()
    except ValueError as exc:
        print(str(exc))
        return 1
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
