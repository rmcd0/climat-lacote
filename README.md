# Climat La Côte

Indicateurs climatiques locaux de La Côte (Vaud, Suisse), mis à jour chaque semaine à partir de l'open data de MétéoSuisse. Pipeline ouvert, automatisé et reproductible : n'importe qui peut refaire le calcul et obtenir les mêmes chiffres. La méthode complète est publiée sur le site, page « Sources et méthode ».

## Zones et stations

| Zone | Température | Pluie | Neige fraîche |
|---|---|---|---|
| Lac ouest | Genève-Cointrin (GVE, série homogénéisée) | Genève | Genève |
| Centre et lac | Nyon/Changins (CGI) | Changins (+ Morges) | Genève |
| Jura | La Dôle (DOL) | Longirod (LON) | La Cure (CUE) |

Chaque zone est calculée avec sa propre station. Les stations ne sont jamais moyennées entre elles.

## Fonctionnement

Le workflow **Mise à jour hebdomadaire** (`.github/workflows/weekly.yml`) tourne chaque lundi à 11 h 47 UTC :

1. tests du code de calcul ;
2. récolte des fichiers MétéoSuisse via l'API STAC de data.geo.admin.ch, avec contrôle des empreintes SHA-256 ;
3. calcul des indicateurs définis dans `config/indicators.toml` ;
4. validation contre les valeurs officielles de MétéoSuisse ; un écart non expliqué bloque tout ;
5. publication sur GitHub Pages, et archivage des chiffres sur la branche `data` s'ils ont changé.

Si une étape échoue, le site garde la version précédente et l'indique si le dernier calcul a plus de 15 jours. Le même workflow se réactive via l'API GitHub à chaque passage, pour ne pas être désactivé après 60 jours sans activité dans le dépôt.

Autres workflows, lancés à la main : **Inventaire des données** (ce qui existe chez MétéoSuisse pour chaque station, depuis quand, avec quels trous).

## Structure

```
config/       sources.toml (collections, stations, paramètres), zones.toml (zones, stations, références),
              indicators.toml (définition unique des indicateurs, règles de validation)
pipeline/     stac.py (accès API), data.py (lecture des séries), compute.py (calcul et validation),
              publish.py (assemblage du site), inventory.py (inventaire)
site/         index.html + app.js : le site statique, qui lit data/climat.json et data/manifest.json
tests/        tests sans réseau (python -m unittest discover -s tests)
CHANGELOG.md  décisions de méthode datées
```

## Refaire le calcul

Python 3.12 ou plus, aucune dépendance externe :

```bash
python -m unittest discover -s tests   # tests
python -m pipeline.compute             # récolte + calcul + validation → data/derived/, report/
python -m pipeline.publish             # assemble le site → _site/
python -m http.server -d _site 8000    # voir le site sur http://localhost:8000
```

## Sources

Source des données : MétéoSuisse (Office fédéral de météorologie et de climatologie), [open data](https://www.meteoswiss.admin.ch/services-and-publications/service/open-data.html). Scénarios (à venir) : MeteoSwiss & ETH Zurich (2025), Climate CH2025, [doi:10.18751/climate/scenarios/ch2025/data/1.0](https://doi.org/10.18751/climate/scenarios/ch2025/data/1.0).

## Licences

- **Code** : [EUPL 1.2](LICENSE) (European Union Public Licence). Texte officiel dans les 23 langues de l'UE, français compris : [joinup.ec.europa.eu](https://joinup.ec.europa.eu/collection/eupl/eupl-text-eupl-12).
- **Données calculées et textes** : CC BY 4.0, avec la mention « Source : MétéoSuisse ».

Site amateur, bénévole, indépendant et non partisan. Il n'est ni affilié à MétéoSuisse ni approuvé par elle : il affiche ses données publiques. Signaler une erreur : [ouvrir un ticket](../../issues).
