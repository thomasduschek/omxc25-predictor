# OMXC25 Predictor: OAM-prøvekørsel og free-float-scenarier

**Ikke aktiveret.** Denne pakke ændrer ingen GitHub Actions, databasetabeller,
Render-indstillinger eller produktionsfaktorer.

## Installation og kørsel fra repository-roden

```bash
# Ubuntu: pdftotext kommer fra poppler-utils
python -m src.free_float_sources.oam_treasury --as-of 2026-12-03 --baseline-db db/omxc25.duckdb
python -m src.free_float_sources.oam_treasury --as-of 2026-10-10 --baseline-db db/omxc25.duckdb
python -m src.free_float_review --db db/omxc25.duckdb --snapshot 2026-12-03 \
  --factors config/free_float_review_2026-12-03.csv --forecast
python -m pytest -q
```

OAM-scanneren bruger den offentlige Finanstilsynet-API uden login. Den scanner
fire verificerede udstedere og standardmæssigt 14 dage bagud. Den gemmer både
offentliggørelses- og registreringstidspunkt, og søgeresultater deduplikeres
på OAM-ID. Søgefejl eller ufuldstændig paginering stopper kørslen. Afvigende,
manglende eller uklassificerede bilag, samt alle aktieklassekonflikter, sættes
til gennemgang. En kandidatrække er et dokumentfund, ikke et godkendt input.
OAM-datoen må ikke bruges som beholdningsdato uden en selvstændig kontrol.
Ingen ny meddelelse eller ingen eksisterende baseline betyder ikke nul.

Hvis --baseline-db bruges, åbnes DuckDB direkte i read_only-tilstand.
Ved --forecast opdateres alene en isoleret midlertidig kopi. Selve Input-DB
kan valideres med SHA-256 før og efter kørsel. Scenariefilens flag
`preliminary`, `mixed_dates` og `scenario` er tilsigtede: tallene
er ikke godkendte produktionsfaktorer eller officielle Nasdaq-faktorer.

## Observeret i live-prøven

- 14-dagesvinduet til 3. december fandt 4 meddelelser. Alm. Brand
  (OAM 400002991): 58.514.292 mod 42.631.546 i den eksisterende baseline.
  Schouw (400002925): 2.905.759 mod 2.667.876 i baseline.
- Historisk stikprøve til 10. oktober fangede ChemoMetec (400000609):
  239.950; offentliggjort 2. oktober og registreret 7. oktober.
  Der lå ingen ChemoMetec-baseline i denne tabel. En Schouw-meddelelse
  med HTML frem for PDF kan nu læses via samme rapporttrin. Alle ni tidligere
  markeringer uden PDF i 90-dagesprøven indeholdt HTML med et eksplicit
  beholdningstal. For uge 45 var det 2.863.592 (11,45 %), jf. [selskabsmeddelelsen](https://www.globenewswire.com/news-release/2026/11/09/3398474/0/en/schouw-co-share-buy-back-programme-week-45-2026.html).
- Med de foreløbige scenarieværdier på snapshot fra 3. december flytter
  ChemoMetec ind i Top 35 på bekostning af ROCKWOOL A. Prognosen for juni
  2027 viser stadig ingen ind- eller udtrædelser; AMBU B er fortsat på
  den forventede grænse for C25. Det er en følsomhedstest, ikke en ny prognose.

## Produktionsporte

1. Godkend den fulde udsteder-/aktieklassekobling. En simpel navneaudit mod
   den offentlige OAM-liste gav 5 værdipapirer med verificeret pilotudsteder,
   70 entydige, men uverificerede navnematches og 40 uden match (115 i alt).
   Brug aldrig navnematch alene som CVR/LEI-validering. Alle flerklasseudstedere skal verificeres
   særskilt. Børsnoterede udenlandske udstedere kan kræve en anden kilde.
2. Start med et rapporttrin før free-float-opdateringen; kør en bred
   parallelprøve. API-udfald må ikke stoppe den eksisterende dataindsamling,
   men skal fremgå eksplicit i rapporten. Mål dækning og sammenlign med
   issuer/Nasdaq-kilder; test formater uden PDF, reviderede meddelelser,
   annulleringer, salg og separat aktieklassebeholdning.
3. Før nogen automatisk skrivning: kræv verificeret beholdningsdato, ISIN/
   aktieklasse, konsistent kapitalgrundlag og kildeprioritet. Integrér
   OAM-kandidater i den eksisterende kildehistorik, bevar godkendte
   manuelle observationer, dedupliker på tværs af kilder, og opret
   auditspor for ændringer. En periodekørsel bør samle sene registreringer
   op uden for det daglige overlap. Kør kontrol af faktorhistorik og
   prognosekonsekvens før ændringer slås til samlet.
4. Afklar DSV/NOVO B, ROCKWOOL A/B, præcist aktieantal for Alm. Brands
   hovedaktionær, nyere insiderbeholdninger for ChemoMetec samt valuta-
   og kvalitetskontrol. Render-synkronisering, domæne og notifikationer
   er særskilte spor og ændres ikke af denne pakke.

Kilde: https://www.techinfo.dfsa.dk/web-service-specifications/public-api

## Supplerende ejerafklaring: DSV og NOVO B

- **NOVO B:** Novo Holdings' nominelle B-kapital på 17.756.050 kr. pr.
  31. december 2025 svarer til 177.560.500 B-aktier. Sammenholdt med
  59.853.131 egne B-aktier efter handlerne til 27. november 2026 og
  3.390.128.000 udstedte B-aktier giver det ca. 93,00 % før andre
  strategiske poster (mod 95 % i snapshot). De to observationsdatoer
  er forskellige; bekræft at Novo Holdings' antal er uændret før
  produktion. Træk ikke A-aktier eller stemmeprocenter fra B-klassen.
  [Årsrapport](https://annualreport.novonordisk.com/2025/strategic-aspirations/financial-performance.html) ·
  [Tilbagekøb, 30. november](https://www.sec.gov/Archives/edgar/data/353278/000117184326007766/f6k_113026.htm)
- **DSV:** Agility Global er et børsnoteret selskab, ikke en fondsforvalter.
  DSV oplyser 19.304.348 aktier i den seneste fundne detaljerede flagning;
  Agility bekræfter omkring 19,3 mio. aktier i Q3 2026. DSV oplyser også
  2.147.710 egne aktier ud af 240.444.523 udstedte. At fratrække begge
  poster giver ca. 91,08 %, og at fratrække alene egne aktier giver
  ca. 99,11 %, mod 82 % i snapshot. Basisscenariet følger Nasdaqs
  alternative ejerkategorier; verificér behandlingen af Agilitys
  afdækkede post før produktion. DSV's IR-side beskriver 100 % free float,
  som ikke i sig selv fastlægger Nasdaq-indeksets faktor.
  [Flagning](https://investor.dsv.com/news-releases/news-release-details/dsv-1158-major-shareholder-announcement) ·
  [Agility Q3](https://agility.com/news/agility-global-reports-22-revenue-growth-in-q3-2026-approves-75-million-interim-dividend/) ·
  [DSV tilbagekøb](https://investor.dsv.com/index.php/news-releases/news-release-details/dsv-1184-share-buyback-dsv) ·
  [Nasdaqs ejerkategorier](https://indexes.nasdaqomx.com/docs/Nasdaq_Index_Methodology_Guide.pdf#page=15)
