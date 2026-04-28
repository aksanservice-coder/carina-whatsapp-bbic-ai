# Carina AI MVP Skeleton

FastAPI-skelett för att ta emot WhatsApp-ljudmetadata, routa till ärenden och köra en stubbad pipeline:
`download -> transcribe -> clean -> summarize -> docx -> upload`.

## Ingår i denna version
- FastAPI backend
- SQLite + SQLAlchemy
- Alembic migration
- PII-säker grundloggning (redaktion)
- Datamodeller enligt plan
- `GET /health`
- `POST /webhooks/whatsapp` (mockbar)
- Service-stubs (inga riktiga externa API-anrop) + riktig lokal Whisper-transkribering
- BBIC-strukturerad sammanfattning via lokal stub med versionerad promptmall (`bbic_v1`)
- Riktig lokal DOCX-generering via `python-docx`
- Pipeline-stub
- Pytest-tester för health, webhook och case routing

## Ingår inte i denna version
- Riktig Meta WhatsApp Cloud integration
- Riktig Azure OpenAI integration
- Riktig Microsoft Graph integration

## 1) Installera
```powershell
# kör från projektroten
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .[dev]
```

## 2) Konfiguration
```powershell
Copy-Item .env.example .env
```
Justera värden i `.env` vid behov.

Whisper-defaults i `.env` (anpassat för svag lokal dator):
- `WHISPER_MODEL_SIZE=small`
- `WHISPER_COMPUTE_TYPE=int8`
- `WHISPER_LANGUAGE=sv`
- `TRANSCRIPTION_MOCK_ENABLED=true` (behåll `true` i tester; sätt `false` för riktig lokal transkribering)
- `DOCUMENT_OUTPUT_DIR=generated_documents` (lokal mapp för skapade Word-dokument)

## 3) Kör migrationer
```powershell
alembic upgrade head
```

## 4) Starta API
```powershell
uvicorn app.main:app --reload
```

## 5) Testa endpoints
- Health:
```powershell
Invoke-RestMethod -Method GET http://127.0.0.1:8000/health
```

- Webhook mock:
```powershell
$payload = @{
  whatsapp_message_id = "wamid-demo-1"
  from_number = "+46700000000"
  timestamp = (Get-Date).ToString("o")
  media = @{
    id = "media-demo-1"
    mime_type = "audio/ogg"
    duration_sec = 10
  }
} | ConvertTo-Json -Depth 4

Invoke-RestMethod -Method POST -Uri http://127.0.0.1:8000/webhooks/whatsapp -ContentType "application/json" -Body $payload
```

För okänt nummer returneras status `needs_mapping` och meddelandet sparas i DB.

Om nummer ar kopplat till case och pipeline kor klart, skapas en DOCX lokalt i `generated_documents/`
(eller mapp fran `DOCUMENT_OUTPUT_DIR`).

## 6) Kör tester
```powershell
pytest -q
```

## 7) Whisper-profiler
Lokal dator (Intel i3 / 8 GB RAM, CPU):
- `WHISPER_MODEL_SIZE=small`
- `WHISPER_COMPUTE_TYPE=int8`
- `WHISPER_LANGUAGE=sv`
- `WHISPER_DEVICE=cpu`

Simplepod/server senare:
- `WHISPER_MODEL_SIZE=large-v3`
- `WHISPER_COMPUTE_TYPE=float16`
- `WHISPER_LANGUAGE=sv`
- `WHISPER_DEVICE=cuda`

Observera:
- Byt modell endast via `.env`; ingen kodandring behovs.
- Tjansten loggar inte transkriberad text.

## 8) ffmpeg-krav
`faster-whisper` kraver ffmpeg tillgangligt i PATH for vissa ljudformat.

Snabbkontroll:
```powershell
ffmpeg -version
```

Om kommandot inte hittas:
1. Installera ffmpeg pa datorn.
2. Lagg ffmpeg-binarmappen i PATH.
3. Starta om terminalen.

## 9) BBIC-sammanfattning (lokal stub)
BBIC-sammanfattningen skapas lokalt utan extern AI-tjanst i detta steg.

Egenskaper:
- Versionerad promptmall: `prompt_version=bbic_v1`
- Struktur under fasta rubriker:
  - Barnets situation / aktuell information
  - Halsa
  - Skola/forskola
  - Kanslor och beteende
  - Familj och relationer
  - Risker eller oro
  - Styrkor och skyddsfaktorer
  - Behov av uppfoljning
  - Oklart / behover kontrolleras
- Markerar alltid att texten ar ett AI-genererat utkast.
- Skapar inga beslut eller rekommendationer som fakta.
- Ska inte hitta pa uppgifter som inte finns i transkriberingen.

Viktigt:
- Sammanfattningen ar endast ett granskningsutkast.
- Socialsekreterare maste kontrollera allt manuellt innan dokumentation eller atgard.

## 10) DOCX-generering
Dokumentet innehaller:
- Titel: `Ljudanteckning - AI-genererat utkast`
- Varning overst: `AI-genererat utkast - maste granskas manuellt`
- Metadata: datum/tid, WhatsApp message id, maskerat telefonnummer, case id/case code
- Avsnitt: ra transkribering, rensad transkribering, BBIC-sammanfattning
- Avsnitt: manuell granskning (Granskad av, Datum, Kommentar)

Filnamn ar PII-sakra och skapas som:
- `case_<case_id>_<YYYYMMDD_HHMM>_<message_id_short>.docx`
- eller med kontaktlabel nar label finns:
- `<label>_<YYYYMMDD_HHMM>_<message_id_short>.docx`
- Exempel: `generated_documents/Familjen_Andersson/Anna_Andersson_20260428_1345_abcd1234.docx`

## 11) Admin CLI for case och telefonnummer
CLI gor att du kan hantera case och kopplingar lokalt utan manuell DB-redigering.

Skapa case:
```powershell
python -m app.cli create-case --case-code "ANDERSSON" --display-name "Familjen Andersson" --folder-path "Familjen_Andersson"
```

Lagg till telefonnummer (svensk normalisering, t.ex. `070...` till `+4670...`):
```powershell
python -m app.cli add-phone --case-code "ANDERSSON" --phone "0701234567" --label "Anna Andersson"
python -m app.cli add-phone --case-code "ANDERSSON" --phone "0731234567" --label "Johan Andersson"
```

Sakerhetsregel vid aktiv case-koppling:
- Om nummer redan ar kopplat till annat aktivt case stoppas flytt automatiskt.
- Explicit flytt kravs med:
```powershell
python -m app.cli add-phone --case-code "NYTT_CASE" --phone "0701234567" --label "Anna Andersson" --confirm-reassign
```

Lista case:
```powershell
python -m app.cli list-cases
```

Lista telefonnummer per case (maskerade nummer):
```powershell
python -m app.cli list-phones --case-code "ANDERSSON"
```

Hantera needs_mapping:
```powershell
python -m app.cli list-unmapped
python -m app.cli map-message --message-id 123 --case-code "ANDERSSON"
```

## 12) Lokal end-to-end demo (utan riktig WhatsApp)
Kor hela flodet lokalt: case + telefon -> mock incoming message -> pipeline -> DOCX.

Exakt demo-kommando:
```powershell
python -m app.cli demo-run --case-code "ANDERSSON" --display-name "Familjen Andersson" --folder-path "Familjen_Andersson" --phone "0701234567" --label "Anna Andersson"
```

Vad demo-run gor:
1. Skapar case om det saknas.
2. Kopplar telefonnummer till case om det saknas.
3. Skapar mock incoming message.
4. Tvingar mock-transkribering for att fungera utan ljudfil.
5. Kor pipeline och skapar DOCX.
6. Skriver ut full sokvag till skapad DOCX.

Exempel pa skapad path:
- `generated_documents/Familjen_Andersson/Anna_Andersson_20260428_1345_abcd1234.docx`

## 13) Lokal granskningsvy via CLI
Lista senaste meddelanden (maskerade nummer):
```powershell
python -m app.cli list-messages
```

Visa status for ett meddelande:
```powershell
python -m app.cli show-message --message-id 123
```

Lista skapade dokument:
```powershell
python -m app.cli list-documents
```

Visa sokvag till senaste dokument:
```powershell
python -m app.cli latest-document
```

Lista felade jobb:
```powershell
python -m app.cli list-failed-jobs
```

Notera:
- CLI visar aldrig raa transkriberingar.
- Telefonnummer maskeras alltid i CLI-output.

## 14) Saker checkpoint innan externa integrationer
Innan riktig WhatsApp, Azure OpenAI, Microsoft Graph och Simplepod aktiveras ska detta vara uppfyllt:

- Kansliga filer och mappar ska vara ignorerade i Git:
  - `.env`
  - `.venv/`
  - `generated_documents/`
  - `*.db`
  - ljudfiler (`*.wav`, `*.mp3`, `*.m4a`, `*.ogg`, `*.aac`, `*.flac`, `audio/`, `uploads/`)
  - certifikat/nycklar (`*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.crt`, `*.cer`, `secrets/`, `certs/`)
  - `__pycache__/`

Snabb kontroll fore commit:
```powershell
git status
git add .
git status
git diff --cached
```

I detta lage ar externa integrationer fortfarande avstangda:
- Ingen riktig WhatsApp-integration
- Ingen riktig Azure OpenAI-integration
- Ingen riktig Microsoft Graph-integration

## Struktur (kort)
- `app/main.py`: app-start och router-registrering
- `app/api/`: endpoints (`health`, `webhooks`)
- `app/db/`: SQLAlchemy base/session/models
- `app/services/`: externa tjänster som stubs
- `app/workers/pipeline.py`: pipeline-stub
- `alembic/`: migrations
- `tests/`: pytest

## Referenser (för implementation/inspiration)
- WhatsApp Cloud API: https://github.com/fbsamples/whatsapp-api-examples
- WhatsApp Postman examples: https://github.com/fbsamples/WhatsApp-Business-API-Postman-Collection
- faster-whisper: https://github.com/SYSTRAN/faster-whisper
- faster-whisper large-v3 model: https://huggingface.co/Systran/faster-whisper-large-v3
- Microsoft 365 / SharePoint Python client: https://github.com/vgrem/office365-rest-python-client
- FastAPI + SQLAlchemy + Alembic inspiration: https://github.com/Describly/fastapi-sqlalchemy-alembic

Principer:
- Referenser används för designmönster och implementation, men repokod klonas inte in i projektet.
- Beroenden installeras via `pyproject.toml` och `pip`.
- All runtime-konfiguration ska ligga i `.env`.

## Kommande steg
- Lägg till `Dockerfile` i nästa iteration för enkel drift på Simplepod.
