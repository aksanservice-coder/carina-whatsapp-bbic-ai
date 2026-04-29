# SECURITY

## Security Baseline
- Anvand aldrig riktiga personuppgifter i test/demo-data.
- Lagg aldrig hemligheter i repo (API-nycklar, tokens, certifikat, privata nycklar).
- AI-genererat utkast maste alltid granskas manuellt innan anvandning.
- Lokal demo ar endast for test och ar inte produktion.

## Repository Hygiene
- Konfiguration med hemligheter ska ligga i `.env` lokalt, aldrig i Git.
- Genererade dokument, databaser, ljudfiler och certifikat ska vara ignorerade enligt `.gitignore`.
- Verifiera alltid `git status` och `git diff --cached` fore commit.
- Innan live-korning: signera av `LIVE_CHECKLIST.md` och dokumentera Go/No-Go.

## Incident Response (om hemlighet råkar committas)
1. Rotera nyckeln/hemligheten omedelbart.
2. Ta bort hemligheten ur Git-historik (rewrite) och validera att den inte langre ar exponerad.
3. Skapa ny säker checkpoint-commit som dokumenterar atgarden.
