# Journal des modifications

Chaque décision de méthode, de source ou de calcul est datée ici, avec sa raison. Les changements de chiffres dus aux données elles-mêmes (nouvelle année, révision de MétéoSuisse) sont visibles dans l'historique de la branche [`data`](../../commits/data).

## 2026-12-30 — Révision des séries de Genève par MétéoSuisse

- Constat : le run du 28 décembre a échoué à la validation. Le fichier annuel homogénéisé de Genève, mis à jour le 25 décembre, contient des valeurs passées révisées ; l'historique journalier date toujours du 18 février. Les deux ne concordent plus (jours de gel : environ 6 de plus par an dans l'officiel jusqu'en 2021, 13 au maximum). Interprétation à confirmer par MétéoSuisse : nouvelle homogénéisation.
- Décision : les 6 comptes de jours de température de Genève utilisent les **valeurs annuelles officielles**, comme la température moyenne. Le recalcul depuis les jours reste un contrôle, à l'unité près.
- Exception temporaire `gve_2026_12` : les écarts sont signalés sans bloquer tant que l'historique journalier est exactement le fichier du 18 février (empreinte SHA-256), dans une limite de 15 jours pour le gel et de 5 pour les autres. Dès que MétéoSuisse le remplace, le contrôle strict revient de lui-même.
- Période sèche : 3 écarts connus ajoutés (2003, 2013, 2019), même raison que les 4 autres.
- Cumul annuel de pluie de Genève : valeurs officielles révisées reprises telles quelles (environ −6 % avant 2010, +6 % de 2011 à 2021). L'écart entre 2016–2025 et 1981–2010 passe de −15,5 % à −7 %.

## 2026-12-17 — Sobriété et simplification

- Mise à jour **hebdomadaire** (lundi, 11 h 47 UTC) au lieu de quotidienne : les indicateurs annuels et les moyennes mensuelles ne changent pas plus souvent. Bandeau « données retardées » après 15 jours (deux passages manqués) au lieu de 36 heures. Workflow renommé `weekly.yml`.
- Le workflow se réactive lui-même via l'API GitHub à chaque passage, pour ne pas être désactivé après 60 jours sans activité dans le dépôt (règle des dépôts publics), sans commit artificiel.
- **Chiffre principal** : moyenne des 10 dernières années complètes à Genève moins la moyenne 1871–1900, refaisable au tableur. Abandon de l'imitation maison de la courbe de tendance de MétéoSuisse (méthode provisoire du 11 décembre) : le site affiche les données, il ne cherche pas à reproduire les produits de MétéoSuisse.
- Graphique des écarts annuels : la courbe lissée est remplacée par une moyenne glissante sur 10 ans.
- Tests de tendance de Mann-Kendall conservés (méthode standard, documentée).
- Mention explicite : site amateur, bénévole, indépendant, non partisan, non affilié à MétéoSuisse ni approuvé par elle.

## 2026-12-16 — Mise en production

- Workflow « Mise à jour quotidienne » (devenue hebdomadaire le 17 décembre) : chaque jour à 11 h 47 UTC, tests, récolte, calcul, validation, puis publication sur GitHub Pages seulement si tout est vert. Les données calculées sont archivées sur la branche `data` quand elles changent.
- Le site lit les données réelles (`data/climat.json`, `data/manifest.json`) à la place des données simulées du prototype.
- Pages « Demain » (projections CH2025) et « Ce que ça change » (volets d'impacts) affichées « en préparation » : aucun chiffre projeté ni aucun texte d'impact n'est publié avant calcul, validation et relecture.
- Saisons et « Où en est l'année ? » : calculés sur les moyennes mensuelles officielles de MétéoSuisse ; normale mensuelle 1991–2020.
- Neige fraîche : la zone Centre utilise Genève (Changins ne mesure pas la neige fraîche) ; la zone Jura utilise La Cure.
- Marquage « relevés manuels avant 1981 » limité aux stations automatiques (Changins, La Dôle).

## 2026-12-16 — Validation contre MétéoSuisse

- Les 6 comptes de jours de Genève (été, canicule, ≥ 35 °C, nuits tropicales, gel, sans dégel) sont identiques aux valeurs officielles, 1959–2025.
- Plus longue période sèche : règle MétéoSuisse identifiée par diagnostic, la période est coupée au 31 décembre. Quatre écarts restants (1960, 1971, 1980, 1985) documentés : MétéoSuisse calcule sur une pluie journalière homogénéisée non publiée.
- Moyenne annuelle de température : la moyenne des valeurs journalières dépasse toujours la moyenne annuelle officielle, de 0 à 0,12 °C, dans les trois stations. Décision : moyennes annuelles officielles utilisées telles quelles ; recalcul conservé comme contrôle (tolérance 0,15 °C). Question à poser à MétéoSuisse.

## 2026-12-16 — Indicateurs et références

- 13 indicateurs définis dans `config/indicators.toml` (source unique pour le calcul, le site et la page méthode).
- Courbe longue de Genève tracée depuis 1864 ; la moyenne annuelle publiée depuis 1753 est mentionnée, pas tracée (conditions de mesure différentes avant le réseau national).
- Comptes de jours de Genève depuis 1959, comme MétéoSuisse.

## 2026-12-15 — Sources et zones

- Inventaire réel des données (workflow « Inventaire des données »).
- St-Prex écartée (station de vent uniquement). Bière écartée pour la température (mesurée seulement depuis décembre 2009).
- Trois zones de température : Lac ouest (Genève), Centre et lac (Changins), Jura (La Dôle), jamais moyennées entre elles. Pluie et neige complétées par le réseau manuel (Morges, Longirod, La Cure, etc.).
- Période de référence commune 1981–2010 (plus ancienne période de 30 ans commune aux trois stations sans la rupture de 1981) ; Genève garde en plus 1871–1900 et 1961–1990.
- Récolte quotidienne à 11 h 47 UTC ; archivage sur la branche `data` seulement si les chiffres changent.
- Licence du code : EUPL 1.2 ; données calculées : CC BY 4.0, « Source : MétéoSuisse ».

## 2026-12-11 — Prototype

- Méthode du chiffre principal arrêtée avant les données réelles : courbe de tendance lissée sur 30 ans moins la moyenne 1871–1900 (méthode provisoire, à remplacer par celle de MétéoSuisse).
- Pas de données en direct : le site décrit le climat, pas la météo.
