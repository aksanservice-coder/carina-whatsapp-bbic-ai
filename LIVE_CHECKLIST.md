# LIVE_CHECKLIST

## 1) Status idag (lokalt klart)
- FastAPI, DB, webhook, pipeline, BBIC, DOCX och CLI finns.
- Feature flags ar avstangda som default:
  - `WHATSAPP_ENABLED=false`
  - `AZURE_OPENAI_ENABLED=false`
  - `GRAPH_ENABLED=false`
  - `TRANSCRIPTION_MOCK_ENABLED=true`
- Dockerfiler och `docker-compose.yml` finns.
- Senaste lokal teststatus: `pytest -q` ska vara gront innan live.

Ready/Not-ready just nu:
- `NOT READY FOR LIVE` tills punkterna nedan ar avklarade och signerade.

Blockerande punkter fore live:
- Meta WhatsApp setup klar och verifierad.
- Azure OpenAI setup klar och verifierad.
- Microsoft Graph/SharePoint setup klar och verifierad.
- Deploymiljo med Docker verifierad (`health`, `readiness-check`, backup/rollback testat).

## 2) WhatsApp setup (Meta)
1. Skapa/oppna Meta app och aktivera WhatsApp product.
2. Koppla WABA + telefonnummer i WhatsApp Manager.
3. Satt env:
   - `WHATSAPP_ENABLED=true`
   - `WHATSAPP_VERIFY_TOKEN`
   - `WHATSAPP_APP_SECRET`
   - `WHATSAPP_ACCESS_TOKEN`
   - `WHATSAPP_PHONE_NUMBER_ID`
4. Webhook:
   - Callback URL: `/webhooks/whatsapp`
   - Verify-token maste matcha exakt.
5. Verifiera i test:
   - signaturvalidering fungerar
   - endast audio behandlas
   - okanda nummer sparas som `needs_mapping`.

## 3) Azure OpenAI setup
1. Skapa/validera Azure OpenAI-resurs och deployment.
2. Satt env:
   - `AZURE_OPENAI_ENABLED=true`
   - `AZURE_OPENAI_ENDPOINT`
   - `AZURE_OPENAI_API_KEY`
   - `AZURE_OPENAI_DEPLOYMENT`
   - `AZURE_OPENAI_API_VERSION`
3. Rekommenderade driftvarden:
   - `AZURE_OPENAI_TEMPERATURE=0`
   - timeout/retry enligt `.env`.
4. Verifiera output:
   - alla BBIC-rubriker finns
   - ingen beslutston/rekommendation som fakta
   - fallback fungerar vid API-fel.

## 4) Microsoft Graph/SharePoint setup
1. Skapa Entra App Registration med certifikat (app-only).
2. Tilldela Graph-behorighet:
   - `Sites.Selected`
   - admin consent.
3. Ge appen site-rattigheter (write) pa ratt SharePoint-site.
4. Satt env:
   - `GRAPH_ENABLED=true`
   - `GRAPH_AUTH_MODE=certificate`
   - `GRAPH_TENANT_ID`
   - `GRAPH_CLIENT_ID`
   - `GRAPH_CERT_PATH`
   - `GRAPH_CERT_THUMBPRINT`
   - `GRAPH_DRIVE_ID`
   - `GRAPH_SITE_HOSTNAME` + `GRAPH_SITE_PATH` (eller `GRAPH_SITE_ID`)
5. Verifiera:
   - upload hamnar i ratt case-folder
   - `graph_item_id` och `graph_web_url` sparas.

## 5) Docker/deploy setup
1. Kontrollera `.env`/secrets i malmiljo.
2. Kor:
   - `docker compose config`
   - `docker compose build`
   - `docker compose up -d`
3. Kontrollera:
   - `GET /health` = 200
   - `docker compose exec carina python -m app.cli readiness-check`
4. Volymer ska vara mountade:
   - `/app/database`
   - `/app/generated_documents`
   - `/app/encrypted_audio`
   - `/app/models`
5. Om GPU ska anvandas senare:
   - `WHISPER_DEVICE=cuda`
   - `WHISPER_MODEL_SIZE=large-v3`
   - `WHISPER_COMPUTE_TYPE=float16` (fallback `int8_float16`).

## 6) Sakerhetskontroller fore live
- Inga riktiga personuppgifter i test/demo-data.
- Inga hemligheter/certifikat i repo.
- `.env`, DB, dokument och audiofiler ar ignorerade i git.
- Loggar innehaller inte raa transkriberingar eller kanslig fritext.
- Texten `AI-genererat utkast – maste granskas manuellt` finns i dokumentflodet.
- Manuell granskningsrutin hos socialsekreterare ar beslutad.

## 7) Testordning for forsta live-test
1. Starta med alla integrationer av:
   - kontrollera baseline (`health`, `readiness-check`, demo-flow).
2. Aktivera endast WhatsApp:
   - verifiera inkommande audio -> DB + routing.
3. Aktivera endast Azure OpenAI:
   - verifiera BBIC-sammanfattning och policykontroller.
4. Aktivera endast Graph:
   - verifiera uppladdning till ratt mapp.
5. Aktivera alla tre:
   - kor ett kontrollerat end-to-end test med syntetisk data.
6. Dokumentera resultat och avvikelser efter varje steg.

## 8) Rollback-plan
1. Anvand immutabla image-taggar (`carina-ai:<git-sha>`).
2. Ta backup av volymer innan release:
   - database
   - generated_documents
   - encrypted_audio
3. Vid fel:
   - byt till tidigare image-tag
   - `docker compose up -d`
   - aterstall DB-backup om schema/data paverkats.
4. Verifiera efter rollback:
   - `/health`
   - `readiness-check`
   - test av webhook-ingang.

## 9) Go/No-Go-signoff
- WhatsApp setup: [ ] Klar  [ ] Ej klar
- Azure OpenAI setup: [ ] Klar  [ ] Ej klar
- Graph setup: [ ] Klar  [ ] Ej klar
- Docker drift verifierad: [ ] Klar  [ ] Ej klar
- Sakerhetskontroller godkanda: [ ] Klar  [ ] Ej klar
- Rollback testad: [ ] Klar  [ ] Ej klar

Beslut:
- [ ] GO LIVE
- [ ] NO-GO

Ansvarig:
- Namn:
- Datum:
- Kommentar:
