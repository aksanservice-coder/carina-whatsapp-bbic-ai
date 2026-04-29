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
- BBIC-strukturerad sammanfattning med mock/default och feature-flaggad Azure OpenAI-live-vag
- Riktig lokal DOCX-generering via `python-docx`
- Pipeline-stub
- Microsoft Graph/SharePoint-uppladdning implementerad bakom feature flag (`GRAPH_ENABLED`)
- WhatsApp Cloud API-webhook/mediaflode implementerat bakom feature flag (`WHATSAPP_ENABLED`)
- Pytest-tester för health, webhook och case routing

## Ingår inte i denna version
- Live-korning mot Meta WhatsApp ar avstangd som default (`WHATSAPP_ENABLED=false`)
- Live-korning mot Azure OpenAI ar avstangd som default (`AZURE_OPENAI_ENABLED=false`)
- Live-korning mot Microsoft Graph ar avstangd som default (`GRAPH_ENABLED=false`)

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
- `GRAPH_ENABLED=false` (mock-lage for Graph i tester/lokal standard)
- `AZURE_OPENAI_ENABLED=false` (mock-lage for BBIC i tester/lokal standard)
- `WHATSAPP_ENABLED=false` (mock-lage for webhook/media i tester/lokal standard)

WhatsApp live-konfig i `.env`:
- `WHATSAPP_ENABLED=true`
- `WHATSAPP_VERIFY_TOKEN=...`
- `WHATSAPP_APP_SECRET=...`
- `WHATSAPP_ACCESS_TOKEN=...`
- `WHATSAPP_PHONE_NUMBER_ID=...`
- `WHATSAPP_GRAPH_API_VERSION=v23.0`
- `WHATSAPP_TIMEOUT_SEC=30`
- `WHATSAPP_RETRY_MAX=2`
- `WHATSAPP_MEDIA_DIR=/app/encrypted_audio`
- `WHATSAPP_MEDIA_ENCRYPTION_KEY=<base64-nyckel-32-byte>`
- `WHATSAPP_MEDIA_RETENTION_HOURS=72`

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

- Webhook verify (Meta GET handshake):
```powershell
Invoke-RestMethod -Method GET "http://127.0.0.1:8000/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=replace_me&hub.challenge=12345"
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

## 9) BBIC-sammanfattning (mock + Azure feature flag)
BBIC-sammanfattningen kor i mock-lage som default, men kan aktiveras mot Azure OpenAI.

Egenskaper:
- Versionerad promptmall: `BBIC_PROMPT_VERSION=bbic_v1`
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
- Validerar att alla rubriker finns och blockerar beslut/rekommendationston i output.
- Vid ogiltig modelloutput: summarize markeras failed och ett sakert fallback-utkast sparas.

Aktivera Azure-live-lage i `.env`:
- `AZURE_OPENAI_ENABLED=true`
- `AZURE_OPENAI_ENDPOINT=...`
- `AZURE_OPENAI_API_KEY=...`
- `AZURE_OPENAI_DEPLOYMENT=...`
- `AZURE_OPENAI_API_VERSION=2024-10-21`
- `AZURE_OPENAI_TIMEOUT_SEC=30`
- `AZURE_OPENAI_RETRY_MAX=2`
- `AZURE_OPENAI_TEMPERATURE=0`
- `AZURE_OPENAI_MAX_TOKENS=1200`
- `AZURE_OPENAI_SEED=42`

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
- Ingen live-korning mot Microsoft Graph utan explicit aktivering i `.env`

## 15) Microsoft Graph/SharePoint-uppladdning (Steg 10)
Graph-uppladdning ar implementerad och styrs av `.env`.

Aktivera real-lage:
- `GRAPH_ENABLED=true`
- `GRAPH_AUTH_MODE=certificate`
- `GRAPH_TENANT_ID=...`
- `GRAPH_CLIENT_ID=...`
- `GRAPH_CERT_PATH=...` (`.pem`, `.pfx` eller `.p12`, lagras aldrig i repo)
- `GRAPH_CERT_PASSWORD=...` (om kravs)
- `GRAPH_CERT_THUMBPRINT=...`
- `GRAPH_SITE_HOSTNAME=contoso.sharepoint.com`
- `GRAPH_SITE_PATH=/sites/<site-namn>`
- `GRAPH_DRIVE_ID=...`
- `GRAPH_ROOT_FOLDER=CarinaAI`

Beteende:
- Uppladdning sker till `GRAPH_ROOT_FOLDER/<case.sharepoint_folder_path>/<filnamn>`.
- Konflikter hanteras med `rename`.
- Saknad/ogiltig `case.sharepoint_folder_path` ger fail-fast och `job_runs.status=failed`.
- I mock-lage (`GRAPH_ENABLED=false`) returneras stubbat `graph_item_id`/`graph_web_url`.

## 16) WhatsApp Cloud API (Steg 12)
Nar `WHATSAPP_ENABLED=true`:
- `GET /webhooks/whatsapp` verifierar `hub.verify_token` och returnerar `hub.challenge`.
- `POST /webhooks/whatsapp` validerar `X-Hub-Signature-256` med `WHATSAPP_APP_SECRET`.
- Endast inkommande `audio`-meddelanden processas.
- Fel `phone_number_id` eller icke-audio ignoreras sakert.
- Ljud hamtas via Graph API, lagras krypterat lokalt (AES-GCM) och sparas utan PII i filnamn.
- Okanda nummer sparas alltid som `needs_mapping`.

## 17) Readiness-check fore deploy
Kor lokal preflight innan Simplepod/deploy:
```powershell
python -m app.cli readiness-check
```

Readiness-check skriver en rad per kontroll:
- `[PASS]` krav uppfyllt.
- `[WARN]` rekommendation eller ej-blockerande problem (t.ex. ffmpeg/git saknas lokalt).
- `[FAIL]` blockerande fel som maste atgardas fore deploy.

Kontroller som kors:
- `.env` finns (om `READINESS_REQUIRE_ENV_FILE=true`).
- Databas ar natbar.
- Alembic migrationer ar applicerade (current=head).
- `DOCUMENT_OUTPUT_DIR` finns eller kan skapas.
- `ffmpeg -version` (varning om saknas).
- Status for `WHATSAPP_ENABLED`, `AZURE_OPENAI_ENABLED`, `GRAPH_ENABLED`.
- Om integration ar enabled: obligatoriska env-varden valideras.
- Om git finns: kansliga filer ar inte tracked (`.env`, `generated_documents/`, `*.db`, audiofiler).

Vanliga atgarder vid FAIL:
- Saknad `.env`: `Copy-Item .env.example .env`
- Migration mismatch: `alembic upgrade head`
- Saknade enabled-env: fyll i obligatoriska nycklar i `.env` eller stang av flaggan tills integrationen ar redo.

## 18) Docker + Simplepod deploy (Steg 14)
Deployfiler:
- `Dockerfile` (CPU-lage)
- `.dockerignore`
- `docker-compose.yml` (service: `carina`)
- `DEPLOY.md`
- `LIVE_CHECKLIST.md` (master-checklista fore live)

Persistenta volymer i compose:
- `carina_database` -> `/app/database`
- `carina_generated_documents` -> `/app/generated_documents`
- `carina_encrypted_audio` -> `/app/encrypted_audio`
- `carina_whisper_cache` -> `/app/models`

Container-defaults:
- `APP_HOST=0.0.0.0`, `APP_PORT=8000`
- `UVICORN_HOST=0.0.0.0`, `UVICORN_PORT=8000`, `UVICORN_WORKERS=1`
- `DATABASE_URL=sqlite:////app/database/carina.db`
- `DOCUMENT_OUTPUT_DIR=/app/generated_documents`
- `WHATSAPP_MEDIA_DIR=/app/encrypted_audio`
- `WHISPER_MODEL_CACHE_DIR=/app/models`
- `WHATSAPP_ENABLED=false`, `AZURE_OPENAI_ENABLED=false`, `GRAPH_ENABLED=false`
- `TRANSCRIPTION_MOCK_ENABLED=true`

Docker build/start:
```powershell
docker compose build
docker compose up -d
```

Readiness i container:
```powershell
docker compose exec carina python -m app.cli readiness-check
```

Whisper-rekommendationer:
- Lokal CPU: `WHISPER_MODEL_SIZE=small`, `WHISPER_COMPUTE_TYPE=int8`, `WHISPER_DEVICE=cpu`
- Simplepod GPU: `WHISPER_MODEL_SIZE=large-v3`, `WHISPER_COMPUTE_TYPE=float16` (fallback `int8_float16`), `WHISPER_DEVICE=cuda`

Rollback (operativt):
1. Tagga alltid image immutabelt (`carina-ai:<git-sha>`).
2. Ta backup av SQLite-volym innan deploy.
3. Byt tillbaka till tidigare image-tag och kor `docker compose up -d`.
4. Verifiera `GET /health` och `python -m app.cli readiness-check`.

Notera:
- `README.md` beskriver utveckling/lokal drift.
- `DEPLOY.md` beskriver Docker-drift.
- `LIVE_CHECKLIST.md` ar obligatorisk checklista fore forsta livekorning.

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
