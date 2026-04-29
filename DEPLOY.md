# Deploy Guide (Docker + Simplepod)

Denna guide beskriver drift av Carina i Docker med mock-flaggor som default.
Inga externa integrationer kravs for start.
For forsta livekorning: folj alltid `LIVE_CHECKLIST.md` steg for steg.

## 1) Build
```powershell
docker compose build
```

## 2) Start
```powershell
docker compose up -d
```

Kontrollera status:
```powershell
docker compose ps
```

API health:
```powershell
Invoke-RestMethod -Method GET http://127.0.0.1:8000/health
```

## 3) Stop
```powershell
docker compose stop
```

Stop + remove container (volymer kvar):
```powershell
docker compose down
```

## 4) Logs
```powershell
docker compose logs -f carina
```

## 5) Readiness-check i container
```powershell
docker compose exec carina python -m app.cli readiness-check
```

Om du kor med plattform-secrets utan lokal `.env`, satt:
- `READINESS_REQUIRE_ENV_FILE=false`

## 6) Whisper-inställningar

### Lokal/CPU (default)
```env
WHISPER_MODEL_SIZE=small
WHISPER_COMPUTE_TYPE=int8
WHISPER_DEVICE=cpu
TRANSCRIPTION_MOCK_ENABLED=true
```

### GPU senare (Simplepod)
```env
WHISPER_MODEL_SIZE=large-v3
WHISPER_COMPUTE_TYPE=float16
WHISPER_DEVICE=cuda
```

Fallback vid minnesproblem:
```env
WHISPER_COMPUTE_TYPE=int8_float16
```

## 7) Rollback
Anvand alltid immutabla image-taggar.

Exempel:
```powershell
$env:CARINA_IMAGE_TAG="2026-04-29-good"
docker compose up -d
```

Rollback:
```powershell
$env:CARINA_IMAGE_TAG="2026-04-28-stable"
docker compose up -d
```

Verifiera efter rollback:
```powershell
Invoke-RestMethod -Method GET http://127.0.0.1:8000/health
docker compose exec carina python -m app.cli readiness-check
```

## 8) Backup av volumes
Skapa backup-mapp:
```powershell
New-Item -ItemType Directory -Force -Path .\backups | Out-Null
```

Backup av databasvolym:
```powershell
docker run --rm -v carina_carina_database:/from -v ${PWD}\backups:/to alpine sh -c "cp -r /from /to/database_backup"
```

Backup av dokument:
```powershell
docker run --rm -v carina_carina_generated_documents:/from -v ${PWD}\backups:/to alpine sh -c "cp -r /from /to/generated_documents_backup"
```

Backup av krypterat ljud:
```powershell
docker run --rm -v carina_carina_encrypted_audio:/from -v ${PWD}\backups:/to alpine sh -c "cp -r /from /to/encrypted_audio_backup"
```

## 9) Om `nvidia-smi` inte fungerar
1. Kontrollera att host har NVIDIA-drivrutiner installerade.
2. Kontrollera att Simplepod-runtime exponerar GPU till containrar.
3. Testa på host:
```powershell
nvidia-smi
```
4. Testa i GPU-testcontainer:
```powershell
docker run --rm --gpus all nvidia/cuda:12.6.1-cudnn-runtime-ubuntu24.04 nvidia-smi
```
5. Om steg 4 fallerar: fixa driver/runtime innan `WHISPER_DEVICE=cuda`.
6. Tillfällig fallback:
```env
WHISPER_DEVICE=cpu
WHISPER_MODEL_SIZE=small
WHISPER_COMPUTE_TYPE=int8
```

## 10) Exakta kommandon for Simplepod
```powershell
# 1) Lägg in miljövariabler/secrets i Simplepod (inte i git)
# 2) Pulla projektet och gå till mappen
docker compose config
docker compose build
docker compose up -d
docker compose ps
docker compose logs -f carina
docker compose exec carina python -m app.cli readiness-check
```
