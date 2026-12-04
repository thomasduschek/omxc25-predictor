# C25-statusmail for ét valgt værdipapir

## Forhåndsvisning (sender aldrig)

```sh
python -m src.company_status_email --ticker BAVA --frequency daily
python -m src.company_status_email --ticker BAVA --frequency weekly --as-of 2026-12-03
python -m src.company_status_email --ticker 'NOVO B' --frequency weekly
```

Brug én børsnoteret ticker ad gangen. A- og B-aktier summeres ikke. Den
daglige mail viser én handelsdag. Den ugentlige viser ugen fra mandag til
sidste handelsdag i den uge, hvor Nasdaq Copenhagen er åben. En
forhåndsvisning med en midtuge-dato er blot ugen til og med den dato.
Handelsdage kommer fra samme børskalender som prognosen.

Rapporten viser handlede aktier (volumen), handelsværdi og datadækning, plus
samme dags arkiverede free-float-rang og aktuelle/forventede likviditetsrang.
Runrates er gennemsnitlig handelsværdi pr. handelsdag hidtil i referenceperioden
og modellens nødvendige tempo for Top 25 i resten af perioden. Selskaber
uden for kandidatfeltet har ingen likviditetsrang eller Top 25-runrate;
de kan stadig få rapporteret handelsdata og observeret tempo. Forsvundne
rækker antages ikke at være nul. Beløb er i millioner i den lagrede enhed;
databasen har ingen valutakode pr. række.

## Valg og aktivering (efter godkendelse)

Forslaget til integration ligger i `docs/company-status-workflow.patch`.
Det er ikke anvendt i den aktive workflowfil. Efter godkendelse kan trinnet
lægges efter database-commit i det eksisterende GitHub-workflow. Det kører
kun ved en planlagt kørsel i første forsøg og efter en vellykket arkivering
af prognosen. Koden læser databasen read-only og sender ikke en gammel
prognose. SMTP-fejl ændrer ikke Predictoren og genudsendes ikke automatisk.
Et SMTP-svar bekræfter aflevering til leverandøren, ikke indbakkelevering.
Ved tvivl om levering, verificér hos leverandøren før gentagelse.

I repoet: **Settings → Secrets and variables → Actions**.

- Variabler: `C25_STATUS_TICKER` (fx BAVA), `C25_STATUS_FREQUENCY`
  (`daily` eller `weekly`), og `C25_STATUS_ENABLED` (kun `true` aktiverer).
- Secrets: `C25_STATUS_SMTP_HOST`, `C25_STATUS_SMTP_USER`,
  `C25_STATUS_SMTP_PASSWORD`, `C25_STATUS_MAIL_FROM`, `C25_STATUS_MAIL_TO`
  og eventuelt `C25_STATUS_SMTP_PORT` (standard 465, implicit TLS).
  Brug en dedikeret SMTP-konto. Gem aldrig legitimationsoplysninger i repoet
  eller i chat. Der sendes til én eksplicit konfigureret modtager.

Skift mellem daglig/ugentlig ved at ændre variablen. Deaktivér ved at
fjerne eller slå `C25_STATUS_ENABLED` fra. Verificér kalender, afsender
og modtager med en godkendt prøvemail før produktionsbrug.
