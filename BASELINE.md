# Baseline Energy Management System

| KPI | referentie | periode / n | vastgesteld |
|---|---|---|---|
| PV-voorspelling MAE (dag) | 10,5 % (30 d) · 5,2 % (7 d) | 06-09..06-10, n=31 | 07-10 23:15 |
| PV-voorspelling bias | −4,4 % (30 d) · −1,7 % (7 d) | idem | 07-10 23:15 |
| Tekortnachten | 4 / 7 (5,68 kWh) | 30-09..06-10 | 07-10 23:15 |
| Reserve te hoog | 0 / 7 | 30-09..06-10 | 07-10 23:15 |
| Regelverschuiving P1 (bewust, in reserve) | 50 W · ~60 Wh/u tijdens ontlading | 28-09..07-10, n=50 u | 07-10 23:15 (duiding gecorrigeerd 23:45) |
| Gem. vermogen ontlaadvenster | 306 W | 7 nachten | 07-10 23:15 |
| PV-opbrengst | 4,3-12,8 kWh/dag (mediaan 11,2) | 28-09..06-10 | 07-10 23:15 |
| Netimport | 0,6-5,5 kWh/dag (mediaan 2,2) | 28-09..06-10 | 07-10 23:15 |
| MC-tekortkans 22:00, Brier | 0,038 | 30-09..07-10, n=8 | 07-10 23:45 |
| Piekverkoop onder reserve | 0× sinds v5.28.4 | 04-10 10:32..07-10 | 07-10 23:45 |
| PV uurratio werkelijk/Solcast | middag 0,94 · 06-07 en 15-17 UTC 0,52-0,69 | 7 d profiel | 07-10 23:45 |
| PV-voorspelling MAE (dag) | 10,8 % (30 d) · 5,9 % (7 d) | 08-09..07-10 | 08-10 03:40 |
| PV-bias bewolkt >70% / ≤70% | −7,2 % / −4,6 % (MAE 9,5 / 9,5) | 30 d, n=15/13 | 08-10 03:40 |
| Verbruik uurprofiel MAE | 0,13 kWh/u | 7 d leave-one-out | 08-10 03:40 |
| Verbruik nacht 22-09 bias | −0,08 kWh (−3%) · MAE 0,13 | 7 d | 08-10 03:40 |
| Verbruik dagtotaal bias | −0,49 kWh/dag · MAE 0,84 | 7 d | 08-10 03:40 |
| Tekortnachten | 3 / 7 (4,24 kWh) | 01-10..07-10 | 08-10 03:40 |
| Verkoop onder reserve | 0 dagen | 07-10 | 08-10 03:40 |
| Achteraf (uur, 4,22 ct): werkelijk / optimum t.o.v. zonder accu | +0,29 / −0,55 €/dag | 4 dagen | 08-10 03:40 |
| Dagrapport-dekking meetlog | 80,6 % | 07-10 | 08-10 03:40 |
| Nacht-export 00-07 (regelverschuiving −50 W) | 0,43 kWh | nacht 07→08, n=7 u | 08-10 07:40 |
| Nachtverbruik tegen wandeling (22:00→07:40) | +0,29 kWh (+10 %) | 1 nacht | 08-10 07:40 |
| Lange-horizon-extra in de reserve | 1,59-2,11 kWh | 07/08-10 | 08-10 07:40 |
| MC-stand tot het blok na v5.47 (overdag) | 0 % (was 96-100 %) | 08-10 11:41 | 08-10 11:45 |
| Meetlog kwartierdekking na L-EMS-003 | 100 % | 08-10 11:15 | 08-10 11:45 |
| Accurendement AC→AC (Zendure-tellers) | 81,9 % (30 d) · 84,1 % (7 d); geleerd 84,2 % | 08-09..07-10, 215,6 kWh in | 08-10 15:40 |
| MC tot blok overdag buiten pieken | 0-1 % · na huishoudpieken 21-92 % (20 min/dag) | 08-10 07:00-19:40 | 08-10 19:40 |
| PV-voorspelling MAE (dag, day-ahead Solcast) | 9,5 % (30 d) · 5,5 % (14 d) · 6,0 % (7 d); bias −6,2 / −2,7 / −2,5 | 09-09..08-10 | 09-10 03:40 |
| Verbruik uurprofiel MAE | 0,105-0,155 kWh/u | 07-10, 08-10 | 09-10 03:40 |
| Nachtverbruik 22-09 | 2,48 kWh (2,40-2,66) | 7 nachten t/m 07→08 | 09-10 03:40 |
| Nachtimport door Quooker-opwarmen | ~12 Wh/u (~6 Wh × 2/u) | 08-10, 09-10 00-03 | 09-10 03:40 |
| Export tijdens ontlading na L-EMS-005 | 22-27 Wh/u (was 59-65) | 08→09 00-03 u | 09-10 03:40 |
| Achteraf (uur, 4,22 ct): werkelijk / optimum t.o.v. zonder accu | +0,24 / −0,56 €/dag | 5 dagen | 09-10 03:40 |
| Meetlog kwartieren gemeten | 74/96 (20 herstarts) · 76/96 (15) | 08-10, 07-10 | 09-10 03:40 |
| Nacht-export 00-07 na L-EMS-005 | 0,163 kWh (−62%) | nacht 08→09 | 09-10 07:40 |
| PV-voorspelling MAE (dag, day-ahead) | 10,7 % (30 d) · 8,1 % (14 d) · 12,1 % (7 d); bias −7,4 / −5,4 / −8,5 | 10-09..09-10 | 10-10 03:40 |
| Meetlog kwartieren gemeten na L-EMS-009 | 93/96 (22 herstarts, 20 over herstart) · pv_onbekend 0 | 09-10 | 10-10 03:40 |
| SoC-sprong vlak boven leeg | 2× in 10 d (4-5 pp ≈ 0,35 kWh) | 30-09..09-10 | 10-10 03:40 |
| MC 22:00 Brier (tot blok) | 0 (n=1) | avond 08-10 | 10-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 10,5 % (30 d) · 8,2 % (14 d) · 12,4 % (7 d); bias −8,0 / −6,2 / −8,9 | 11-09..10-10 | 11-10 03:40 |
| Nabeschouwing: accu leverde / had kunnen (realisatie) | € 3,10 / € 6,51 (48 %) 7 d · € 3,77 / € 11,60 (32 %) 14 d | 27-09..10-10 | 11-10 03:40 |
| Nabeschouwing: gemist door reserve / voorspelling | € 0,48 / € 2,91 (7 d) | 04..10-10 | 11-10 03:40 |
| Besparing t.o.v. zonder accu-sturing (sensor, per dag) | −0,26..+1,06 €; 10-10 € 1,06 | 05..10-10 | 11-10 03:40 |
| Export op een minder duur kwartier dan de dagtop | 10,95 kWh, ~€ 0,41 in 13 d (momentopname) | 28-09..10-10 | 11-10 03:40 |
| Dagrapport-dekking meetlog | 99,2 % (95/96, 12 over herstart) | 10-10 | 11-10 03:40 |
| MC 22:00 Brier (tot blok) | 0 (n=2: 0 %/geen tekort, 100 %/tekort) | avonden 08-10, 09-10 | 11-10 03:40 |
| Tekortnachten | 2 / 7 (04-10 onbekend, 10-10 economisch 2,36 kWh) | 04..10-10 | 11-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 10,7 % (30 d) · 8,8 % (14 d) · 14,7 % (7 d); bias −8,2 / −6,9 / −11,6 | 12-09..11-10 | 12-10 03:40 |
| MC 22:00 Brier (tot blok) | 0 (n=3) | avonden 08..10-10 | 12-10 03:40 |
| Tekortnachten | 1 / 7 (10-10 economisch 2,36 kWh) | 05..11-10 | 12-10 03:40 |
| Besparing t.o.v. zonder accu-sturing (sensor, per dag) | € 1,09 (11-10) · € 1,06 (10-10) | 10..11-10 | 12-10 03:40 |
| HA-herstarts per dag | 40 (11-10, supervisor) · 12 (10-10) | 10..11-10 | 12-10 03:40 |
| Spaarplan vs verkooptoets tot blok (vóór v5.87) | 8,1 vs ≤ 5,5 kWh, werkelijk 4,58 | avond 10-10 | 12-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 11,3 % (30 d) · 17,3 % (14 d) · 17,4 % (7 d); bias −8,7 / −17,3 / −17,4; 14/14 dagen negatief | 21-09..20-10 | 21-10 19:40 |
| Nabeschouwing: accu leverde / had kunnen (realisatie) | € 6,98 / € 7,69 (91 %) 7 d; gemist voorspelling € 1,11, reserve € 0,40 | 14..20-10 | 21-10 19:40 |
| Ochtendpiek vastgehouden (nabeschouwing per dagdeel) | 1,2-2,3 kWh op 4/7 dagen; netto nacht+ochtend ~€ 1,3/week | 14..20-10 | 21-10 19:40 |
| Tekortnachten | 0 / 7 (20-10 0,05 kWh) | 14..20-10 | 21-10 19:40 |
| MC 22:00 Brier (tot blok) | 0,144 (n=7; →20-10 100 % zonder tekort) | 13..19-10 | 21-10 19:40 |
| Planvolging volgens plan | 60,2 % (7 d, 47,9-72,6) | 14..20-10 | 21-10 19:40 |
| Netimport / PV per dag | 6,24 / 7,33 kWh (7 d gem.) | 14..20-10 | 21-10 19:40 |
| Huisverbruik per dag | 9,6 kWh (7,9-10,7) | 14..20-10 | 21-10 19:40 |
| Accucapaciteit nominaal | 11,52 kWh (4 modules sinds 14-10) | v5.97.1 | 21-10 19:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 12,1 % (30 d) · 19,3 % (14 d) · 21,3 % (7 d); bias −10,2 / −19,3 / −21,3; 15 dagen op rij negatief | 22-09..21-10 | 22-10 03:40 |
| Nabeschouwing: accu leverde / had kunnen (realisatie) | € 7,15 / € 8,50 (84 %) 7 d | 15..21-10 | 22-10 03:40 |
| Digital twin accu-inhoud 6 u vooruit, MAE | 1,00 kWh; laden +1,34, nacht −0,73, avond −1,21 (bias) | 20..22-10, n=60 | 22-10 15:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 12,1 % (30 d) · 19,4 % (14 d) · 20,5 % (7 d); bias −10,7 / −19,4 / −20,5; 16 dagen op rij negatief | 23-09..22-10 | 23-10 03:40 |
| Nabeschouwing: accu leverde / had kunnen (realisatie) | € 6,54 / € 7,55 (86,6 %) 7 d; avondpiek −€ 1,92/week (6/7 dagen te veel ontladen) | 16..22-10 | 23-10 03:40 |
| Planvolging volgens plan | 62,3 % (7 d, 52,7-72,6) | 16..22-10 | 23-10 03:40 |
| MC 22:00 Brier (tot blok) | 0,286 (n=7; 2× 100 % zonder tekortnacht) | 16..22-10 | 23-10 03:40 |
| Reservesprong door live verbruikscorrectie | ~1,5 kWh per wissel (= begrenzing); 17 op 22-10 avond, 3 op de reserve zelf na 00:00 | 22..23-10 | 23-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 12,4 % (30 d) · 16,6 % (14 d) · 21,5 % (7 d); bias −10,5 / −15,4 / −18,9; 23-10 eerste dag boven verwachting (+9 %) | 24-09..23-10 | 24-10 03:40 |
| Nabeschouwing: accu leverde / had kunnen (realisatie) | € 5,39 / € 6,58 (81,9 %) 7 d; avondpiek −€ 1,92, ochtendpiek vastgehouden +€ 2,83 | 17..23-10 | 24-10 03:40 |
| Planvolging volgens plan | 61,7 % (7 d); "sturing" 0 op 23-10 | 17..23-10 | 24-10 03:40 |
| MC 22:00 Brier (tot blok) | 0,333 (n=6) | 17..22-10 | 24-10 03:40 |
| Digital twin accu-inhoud 6 u vooruit, MAE | 1,20 kWh (n=60) | 21..24-10 | 24-10 03:40 |

| PV-voorspelling MAE (dag, day-ahead tracker) | 12,1 % (30 d) · 16,5 % (14 d) · 16,4 % (7 d); bias −10,2 / −15,2 / −13,8 | 25-09..24-10 | 25-10 03:40 |
| Nabeschouwing: accu leverde / had kunnen (realisatie) | € 4,96 / € 6,46 (76,8 %) 7 d; avondpiek −€ 1,24, ochtendpiek +€ 2,94 | 18..24-10 | 25-10 03:40 |
| Planvolging volgens plan | 59,9 % (7 d); "sturing" 0 op 23- en 24-10 | 18..24-10 | 25-10 03:40 |
| MC 22:00 Brier (tot blok) | 0,500 (n=6; 3× 100 % zonder tekortnacht) | 18..24-10 | 25-10 03:40 |
| Digital twin accu-inhoud 6 u vooruit, MAE | 1,51 kWh | 24-10 | 25-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 12,6 % (30 d) · 17,1 % (14 d) · 14,5 % (7 d); bias −10,7 / −15,8 / −11,9 | 26-09..25-10 | 26-10 03:40 |
| PV-bias per bewolking (30 d) | ≤ 50 % −13,1 % (n=9) · 50-90 % −13,8 (n=8) · > 90 % −7,1 (n=13) | 26-09..25-10 | 26-10 03:40 |
| Nabeschouwing: accu leverde / had kunnen (realisatie) | € 5,87 / € 6,64 (88 %) 7 d; avondpiek −1,42, ochtendpiek +2,94, nacht −1,73 | 19..25-10 | 26-10 03:40 |
| Planvolging "volgens plan" | 59,9 % (7 d, 52,7-68,8); "sturing" 0-9 per dag (25-10: 7, waarvan 6 in het blok) | 19..25-10 | 26-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 12,5 % (30 d) · 16,8 % (14 d) · 13,8 % (7 d); bias −10,8 / −15,1 / −10,3; L-EMS-025 gecorrigeerd 10,8 tegen ruw 10,2 (5 d) | 27-09..26-10 | 27-10 03:40 |
| Nabeschouwing realisatie (meetlat zonder netladen / met netladen benaderd) | 116,6 % / 73,2 % (7 d) | 20..26-10 | 27-10 03:40 |
| Planvolging volgens plan | 58,6 % (7 d, 43,6-68,8) | 20..26-10 | 27-10 03:40 |
| MC 22:00 Brier (tot blok) | 0,600 (n=5; 1 nacht zonder stand: blok liep al) | 20..25-10 | 27-10 03:40 |
| Digital twin accu-inhoud 6 u vooruit, MAE | 1,83 kWh (n=60) | 26..27-10 | 27-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 12,7 % (30 d) · 15,8 % (14 d) · 14,2 % (7 d); bias −10,9 / −14,1 / −10,7 | 29-09..27-10 | 28-10 03:40 |
| Nabeschouwing realisatie (meetlat met netladen, L-EMS-042) | 52,6 % (€ 1,21 / € 2,30), n=1 | 27-10 | 28-10 03:40 |
| Digital twin MAE: venster met / zonder laadblok | 2,63 / 0,87 kWh (n=30/30) | 25..28-10 | 28-10 03:40 |
| MC 22:00 Brier (tot blok) | 0,414 (n=5) | 20..26-10 | 28-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 13,2 % (30 d) · 16,4 % (14 d) · 11,5 % (7 d); bias −11,5 / −14,7 / −8,0 | 29-09..28-10 | 29-10 03:40 |
| PV day-ahead gecorrigeerd (L-EMS-025) | MAE 9,8 % / bias +0,1 tegen ruw 11,5 % / −8,0 | 22..28-10, n=7 | 29-10 03:40 |
| Nabeschouwing realisatie (meetlat met netladen, L-EMS-042) | 52,6 % (27-10) · 46,4 % (28-10) | n=2 | 29-10 03:40 |
| Digital twin MAE vóór L-EMS-044 | 1,96 kWh (n=60); referentie voor v5.143.0 | 26..29-10 | 29-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 14,7 % (30 d) · 18,8 % (14 d) · 17,1 % (7 d); bias −13,1 / −17,0 / −13,6 | 30-09..29-10 | 30-10 03:40 |
| Nabeschouwing realisatie (meetlat met netladen, L-EMS-042) | 65,4 % (3 d: 52,6 / 46,4 / 80,4) | 27..29-10 | 30-10 03:40 |
| Digital twin MAE groep 'kwartierplan' (na L-EMS-044) | 0,92 kWh (n=43, 3 dagen) tegen 2,13 vóór de bouw (n=17); L-EMS-044 geverifieerd | 29-10 06:40 .. 31-10 07:15 | 31-10 07:40 |
| MC 22:00 Brier (tot blok) | 0,268 (n=4) + 1 nacht in blok (0 %, geen tekort) | 24..29-10 | 30-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 15,0 % (30 d) · 19,3 % (14 d) · 17,1 % (7 d); bias −13,3 / −17,6 / −16,2; 26/30 negatief | 01..30-10 | 31-10 03:40 |
| PV-bias per bewolking (30 d) | ≤ 50 % −17,2 % (n=11) · 50-90 % −14,6 (n=7) · > 90 % −9,1 (n=12) | 01..30-10 | 31-10 03:40 |
| Nabeschouwing realisatie 7 d | 85,5 % (€ 11,34 / 13,27) | 24..30-10 | 31-10 03:40 |
| Verbruik dag, werkelijk − ochtendverwachting | +1,25 kWh/dag (5/7 hoger) | 24..30-10 | 31-10 03:40 |
| MC 22:00 Brier (tot blok) | 0,214 (n=5) | 24..30-10 | 31-10 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 15,7 % (30 d) · 18,5 % (14 d) · 20,7 % (7 d); bias −12,2 / −12,6 / −11,4; 25/30 negatief | 02..31-10 | 01-11 03:40 |
| PV-bias per bewolking (30 d) | ≤ 50 % −17,2 % (n=11) · 50-90 % −16,1 (n=6) · > 90 % −6,1 (n=13) | 02..31-10 | 01-11 03:40 |
| Nabeschouwing realisatie 7 d | 82,0 % (€ 11,45 / 13,97) | 25..31-10 | 01-11 03:40 |
| Verbruik dag, werkelijk − ochtendverwachting | +1,88 kWh/dag (5/7 hoger; weekend +4,94, werkdag +0,66) | 25..31-10 | 01-11 03:40 |
| MC 22:00 Brier (tot blok) | 0,014 (n=5; geen nacht met hoge kans meer in het venster) | 25..31-10 | 01-11 03:40 |
| Digital twin MAE groep 'kwartierplan' | 0,851 kWh (n=60, venster vol) | 29..01-11 | 01-11 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 16,6 % (30 d) · 18,0 % (14 d) · 21,5 % (7 d); bias −13,0 / −12,0 / −12,2; > 90 % bewolking −8,0 | 03-10..01-11 | 02-11 03:40 |
| Nabeschouwing realisatie 7 d | 73,9 % (€ 9,41 / 12,74) — vóór L-EMS-051 | 26-10..01-11 | 02-11 03:40 |
| Verbruik dagtotaal bias 7 d | +1,11 kWh/dag (MAE 1,92); weekend +3,48 (n=3), werkdagen +0,66 (n=5) | 26-10..01-11 | 02-11 03:40 |
| PV-voorspelling MAE (dag, day-ahead tracker) | 18,2 % (30 d) · 21,0 % (14 d) · 28,2 % (7 d); bias −14,6 / −15,1 / −19,9; 25/30 negatief | 04-10..02-11 | 03-11 03:40 |
| PV-bias per bewolking | **vervallen als referentie**: label is de stand om 23:59:50, niet de dag (L-EMS-058) | — | 03-11 03:40 |
| Nabeschouwing realisatie 7 d | 62,8 % (€ 7,58 / 12,07) | 27-10..02-11 | 03-11 03:40 |
| Verbruik dagtotaal bias 7 d | +0,93 kWh/dag (MAE 1,73) | 27-10..02-11 | 03-11 03:40 |
| Planvolging volgens plan | 69,7 % (7 d, 53,7-93,7) | 27-10..02-11 | 03-11 03:40 |

- 03-11 19:31: accu van 4 naar 3 modules (00996 eruit): totaal 8,64 kWh, bruikbaar 7,78 kWh (was 11,52 / 10,37). Referenties in kWh van vóór deze datum niet zonder meer vergelijken.

| PV-voorspelling MAE/bias 7 d | 31,5 % / −23,1 % (30 d 19,3 / −15,8) | 28-10..03-11 | 04-11 03:40 |
| PV-correctie backtest MAE/bias | 17,5 / −8,9 (zonder 21,1 / −17,9) | n=26 dagen | 04-11 03:40 |
| Verbruik dagtotaal bias 7 d | +0,81 kWh/dag (MAE 1,62) | 28-10..03-11 | 04-11 03:40 |
| Achteraf gemist (LP-optimum, 33 u) | € 0,32 (zonder verkoop € 0,22; met 5 ct marge € 0,13) | 04-11 00:00..05-11 09:00 | 05-11 09:15 |
| PV-voorspelling MAE/bias 7 d | 34,4 % / −15,4 % (30 d 20,3 / −14,4) | 29-10..04-11 | 05-11 09:15 |
| Verbruik dagtotaal bias 7 d | +1,05 kWh/dag (MAE 1,86) | 29-10..04-11 | 05-11 09:15 |
| Achteraf gemist (LP-optimum, 33 u) | € 0,54 (zonder verkoop € 0,33; 0 FOUT) | 06-11 00:00..07-11 09:00 | 07-11 09:15 |
| PV-voorspelling MAE/bias 7 d (Solcast 00:00) | 31,3 % / −12,2 % | 31-10..06-11 | 07-11 09:15 |
| Nachtverbruik 22-09 | 2,32 kWh | nacht 06→07 | 07-11 09:15 |
| Achteraf gemist (LP-optimum, 62 kw) | € 0,32 (1 FOUT vastloper ~€ 0,12) | 08-11 16:00..09-11 07:30 | 09-11 07:40 |
| Laadrendement (kalibratie, AC → SoC) | 83,6 % | 08-11 10:45-15:00 | 09-11 07:40 |
| Ontlaad-/laadrendement van de dag (HomeWizard, week) | 99,2 % / 84,0 % (gewogen; plan ~101 %) | 12-11..18-11 | 19-11 06:45 |
| Airco woonkamer, nulmeting oud regime (avond aan, ~15:45-22:00) | 5,9 kWh/d, 0,43 kWh/graad, woonkamer 18,4 / buiten 4,5 °C | 09-11..23-11 (zonder 20-11) | 01-12 06:45 |
| Airco woonkamer, regime 24-11 (werkdag 06:30 19 °C, 16:00 21 °C, 22:00 uit) | 9,7 kWh/d, 0,54 kWh/graad, woonkamer 17,8 / buiten 0,0 °C | 25-11..30-11 | 01-12 06:45 |
| Terugleverbedrag Zonneplan (bedrag / kWh per kwartier) | kwartierprijs, +10 % van de kale prijs in kwartieren met `bonus_active`; geen extra 2 ct | 19-11..12-12, n=144, 48,8 kWh | 15-12 06:45 |
| Thuisaccu na 18-12: 2400 AC (5,76 kWh, 2x AB3000) + 2400 AC+ (2,4 kWh, EMS-grens 600 W) | 8,16 kWh; laden gemeten 3000 W (2140 + 870 W); AC+ levert alleen 800 W; slijtage 1,68 ct/kWh, rendement 81,8 % | 18/19-12 | 19-12 06:45 |
| Fase L1 tijdens netladen met vaatwasser (sinds AC+) / ervoor | 5251-5333 W / hoogstens 4807 W; AC+ laadt 847-978 W, levert 700-717 W | 11..21-12 | 21-12 06:45 |
