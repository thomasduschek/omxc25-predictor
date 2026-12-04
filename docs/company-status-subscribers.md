# Selvbetjent statusmail i OMXC25 Predictor

Under **Statusmail** i sidepanelet vælger brugeren værdipapir, mailadresse
og **Daglig** eller **Ugentlig**. En bekræftelsesmail indeholder et engangslink
med 24 timers gyldighed. Først når modtageren åbner linket og trykker
**Bekræft**, gemmes det aktive abonnement. For at ændre frekvens vælger
brugeren samme mailadresse og værdipapir, og bekræfter det nye valg.
Et link i hver statusmail kan bruges til at afmelde. Det kræver et klik på
en afmeldingsknap, så en automatisk mailforhåndsvisning ikke afmelder.

Statusmailens tal og udsendelsesdage er som i [mailbeskrivelsen](company-status-email.md).
Selvbetjeningen bruger **ikke** den tidligere opsætning med én fast ticker,
frekvens og modtager. Anvend ikke begge workflowforslag.

## Aktivering efter test og godkendelse

1. Vælg en vedvarende, separat PostgreSQL-database, tilgængelig fra den
   eksisterende Render-app og den GitHub-runner, som udsender. Brug
   krypteret, verificeret forbindelse efter leverandørens anvisninger.
   Initialisér separate abonnementstabeller med
   `python -m src.status_subscriptions --init-db` med test-DSN først.
2. Vælg en godkendt mailafsender. **Resend over HTTPS** fungerer også med
   Render Free, der blokerer klassiske SMTP-porte. Verificér et særskilt
   afsenderunderdomæne; behold DNS for hoveddomænets almindelige mail.
   Brug kun de præcise DKIM- og returadresseposter, som Resend viser.
   Del ikke mail- eller DB-adgang i chat.
   Sæt mailnøgler i Render og GitHub Secrets. Brug samme lange, tilfældige
   signeringsnøgle begge steder. Del aldrig nøglen med abonnenter.
3. I **Render**: Sæt `C25_SUBSCRIPTIONS_DB`, `C25_SUBSCRIPTIONS_URL`
   (fast HTTPS-adresse til siden), `C25_SUBSCRIPTIONS_SIGNING_KEY`,
   `STATUS_SMTP_HOST`, `STATUS_SMTP_USER`, `STATUS_SMTP_PASSWORD`,
   `STATUS_MAIL_FROM` og eventuelt `STATUS_SMTP_PORT` (465 som standard).
   Test visning, bekræftelse og afmelding i et afgrænset testmiljø.
4. I **GitHub**: Den inaktive [workflowændring](company-status-subscribers.patch)
   dokumenterer præcise variabel- og secret-navne.
   Trinnet ligger efter en vellykket arkivering og database-commit.
   Det påvirker ikke C25-prognosen, selv hvis udsendelsen fejler. Der sendes
   ikke historiske rapporter, ved en manuel kørsel eller uden dagens arkiv.
5. Når det er aftalt, sæt `C25_SUBSCRIPTIONS_ENABLED=true` i Render
   (formular og bekræftelse) og som GitHub-variabel (statusudsendelse).
   Test en godkendt leverance til én testmodtager,
   og lad den eksisterende adgangsbeskyttelse være uændret.

`python -m src.send_status_subscriptions` uden `--send` viser kun
antal forfaldne rapporter. Det læser kursdatabasen read-only og
rydder op i udløbne abonnementsdata, men reserverer ingen leverancer.
Den planlagte kørsel reserverer én leverance pr. abonnent og dag/uge.
En uafklaret afsendelse gentages ikke automatisk. Ved pause for
statusudsendelser, slå GitHub-variablen fra og behold gerne Render-formularen
åben, så eksisterende modtagere stadig kan afmelde.

Abonnementsdata gemmes ikke i GitHub eller i kursdatabasen. Afmelding
sletter abonnementsrækken, dens leveringshistorik og en afventende ændring
for samme værdipapir. Korte bekræftelsesbegrænsninger er baseret på en
signeret nøgle, ikke en liste over synlige mailadresser; bekræftelseskøen
udløber efter 24 timer. Der logges ikke mailadresser eller personlige links.
Ved driftsgodkendelse skal sideejeren fastlægge privatlivstekst, adgang til
abonnementsdatabasen og den tilhørende backuphåndtering.

## Tests

`python -m pytest -q`. Angiv `C25_TEST_POSTGRES_DSN` for at køre databasedelen
mod et **tomt, særskilt testschema**. Den bruger en falsk SMTP-transport.
Der er ikke kørt SMTP-modtagelse, produktionsmigrering eller live deployment.
