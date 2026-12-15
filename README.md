# Climat La Côte

Indicateurs climatiques locaux de La Côte (Vaud, Suisse), calculés à partir de l'open data de MétéoSuisse. Pipeline ouvert, automatisé et reproductible : n'importe qui peut refaire le calcul et obtenir les mêmes chiffres.

**État : en construction.** Rien n'est encore publié.

## Stations

| Zone | Station de température | Compléments pluie et neige |
|---|---|---|
| Lac ouest | Genève-Cointrin (GVE) | Genève/Aïre (GEA), Jussy (JUS) |
| Centre et lac | Nyon/Changins (CGI) | Morges (MAC) |
| Jura | La Dôle (DOL) | Longirod (LON), La Cure (CUE), Les Bioux (BIO) |

Chaque zone est calculée avec sa propre station. Les stations ne sont jamais moyennées entre elles.

## Fonctionnement

Une fois par jour (11 h 47 UTC), GitHub Actions :

1. récupère les fichiers publiés par MétéoSuisse via l'API STAC de data.geo.admin.ch ;
2. les valide (format, plausibilité, complétude) ;
3. calcule les indicateurs ;
4. publie le site sur GitHub Pages, seulement si la validation est passée.

Les résultats calculés sont archivés sur la branche `data`.

## Sources

Source des données : MétéoSuisse (Office fédéral de météorologie et de climatologie), [open data](https://www.meteoswiss.admin.ch/services-and-publications/service/open-data.html). Scénarios : MeteoSwiss & ETH Zurich (2025), Climate CH2025, [doi:10.18751/climate/scenarios/ch2025/data/1.0](https://doi.org/10.18751/climate/scenarios/ch2025/data/1.0).

## Licences

- **Code** : [EUPL 1.2](LICENSE) (European Union Public Licence). Texte officiel dans les 23 langues de l'UE, français compris : [joinup.ec.europa.eu](https://joinup.ec.europa.eu/collection/eupl/eupl-text-eupl-12).
- **Données calculées et textes** : CC BY 4.0, avec la mention « Source : MétéoSuisse ».

Projet bénévole et indépendant, sans affiliation.
