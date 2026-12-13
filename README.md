# FluoCount

Calcule le pourcentage de cellules fluorescentes à partir de paires d'images de microscopie :
une image en gris (toutes les cellules) et une image fluo (les positives).

Tout tourne sur votre machine ou votre serveur : aucun service tiers, aucune télémétrie, aucun envoi
d'image vers l'extérieur.

**État :** pipeline, API, analyse en arrière-plan, interface web, comptes utilisateurs, sous-projets,
export Excel et images annotées. À venir : écran de validation, un conteneur par analyse.

## Installer

Il faut Docker, 4 cœurs, 8 Go de mémoire et 10 Go de disque. Internet n'est requis que pour la construction.

```bash
git clone https://github.com/FlorentChamault/FluoCount.git && cd FluoCount
echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)" > .env    # autres réglages : voir .env.example
docker compose up -d --build                               # 10 à 20 minutes la première fois
docker compose logs api                                    # affiche le code d'installation
```

Ouvrir <http://127.0.0.1:8095> et créer le premier compte avec ce code. Il est administrateur. Sans ce code,
n'importe qui pourrait s'attribuer une installation accessible depuis le réseau.

Sur un serveur distant, le site n'écoute que sur la machine elle-même. Le mettre en ligne en HTTPS (plus bas),
ou passer par un tunnel depuis votre ordinateur, puis ouvrir la même adresse :

```bash
ssh -L 8095:127.0.0.1:8095 utilisateur@serveur
```

## Utiliser

1. Créer un projet et y glisser toutes les images, gris et fluo ensemble.
2. Vérifier les paires proposées et indiquer la condition de chacune.
3. Régler le diamètre à l'aide du cercle, **un peu plus grand qu'une cellule**, puis lancer l'analyse.
4. Ouvrir chaque paire : ajuster le seuil, cliquer sur une cellule pour corriger son état, ajouter celles qui manquent.
5. Cliquer sur « Exporter en Excel » : résumé par condition avec graphique, détail par paire et par cellule, réglages
   utilisés. Moyennes et graphique sont calculés dans le fichier : ils suivent si un comptage y est modifié.
6. Cliquer sur « Télécharger les images annotées » : un ZIP avec une image PNG par paire, contours et légende compris.

Un projet peut contenir des **sous-projets**, sur un seul niveau : chacun a ses images, ses réglages et ses résultats.
Les téléchargements du projet principal les réunissent, et le graphique Excel les compare. « Modifier le projet »
change son nom, son rangement et le nom de ses conditions ; « Modifier », au bout d'une ligne, agit sur une paire.

| Besoin | Commande |
|---|---|
| Mettre à jour | `git pull`, puis `docker compose up -d --build` |
| Journal des analyses | `docker compose logs -f worker` |
| Arrêter, en gardant les données | `docker compose down` |
| Sauvegarder | copier les volumes `fluocount_db` et `fluocount_data`, pile arrêtée |
| Carte NVIDIA (non testé) | ajouter `-f docker-compose.yml -f docker-compose.gpu.yml` |

## Comptes

- **Inviter** : page « Utilisateurs », réservée aux administrateurs. FluoCount n'envoie aucun courriel : il donne
  un lien à transmettre, valable une fois et sept jours. La personne choisit elle-même son mot de passe.
- **Mot de passe oublié** : un administrateur crée un nouveau lien depuis la même page.
- **Chacun ne voit que ses projets.** Un administrateur voit le nombre de projets et la place qu'ils occupent,
  jamais les images.
- **Plus aucun administrateur ne peut se connecter** : créer un lien depuis le serveur.

  ```bash
  docker compose exec api python -m fluocount_api.secours adresse@exemple.fr
  ```

## Mettre en ligne en HTTPS

Le Caddy du projet répartit les demandes entre le site et l'API, mais ne gère pas le HTTPS. Placer devant
lui le Caddy du serveur, qui obtient le certificat :

1. Créer un enregistrement DNS de type A qui pointe vers le serveur.
2. Ajouter la route au Caddy du serveur, par ContainerPanel ou à la main :

   ```
   fluocount.exemple.fr {
       reverse_proxy 127.0.0.1:8095
   }
   ```

3. Quand le site répond en HTTPS, mettre dans `.env` `LISTEN=127.0.0.1:8095` et `COOKIE_SECURE=true`, puis
   lancer `docker compose up -d`.

**Ne pas laisser `LISTEN=0.0.0.0:8095` sur un serveur public** : Docker contourne le pare-feu `ufw`, et le mot
de passe et les images circuleraient en clair.

## En ligne de commande

```bash
docker build -f worker/Dockerfile -t fluocount-worker .   # ~3 Go, seul moment où Internet est requis

# Les commandes suivantes tournent sans aucun accès réseau.
alias fluocount='docker run --rm --network none --user $(id -u):$(id -g) -v "$PWD":/data fluocount-worker'

# 1. Regarder ce que contient un fichier (ajouter --tags pour tous les détails)
fluocount inspect champ1_gris.tif champ1_fluo.tif

# 2. Analyser une paire
fluocount analyze --gris champ1_gris.tif --fluo champ1_fluo.tif --diametre 80

# … ou un fichier unique qui contient les deux canaux
fluocount analyze --multi champ1.ome.tif --canal-gris 0 --canal-fluo 1 --diametre 80
```

`--diametre` est la taille d'une cellule en pixels, mesurée à peu près sur l'image. **Donnez-le
toujours** : il écarte les poussières et rend l'analyse beaucoup plus rapide.

Résultats, dans `resultats/` :

| Fichier | Contenu |
|---|---|
| `*_superposition.png` | Contours verts = positives, rouges = négatives, gris = écartées. **À regarder à chaque fois.** |
| `*_resultats.json` | Totaux, %, avertissements, paramètres, mesures par cellule |
| `*_labels.npz` | Masque de chaque cellule |

Choix du seuil : `--methode ratio_fond --k 1.4` (défaut), `--methode absolu --seuil 800` ou
`--methode otsu`. Liste complète des options : `fluocount analyze --help`.

## Développement

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -e "pipeline[modele,dev]" -e "api[dev]" -e worker

cd pipeline && ruff check . && mypy src && pytest
FLUOCOUNT_MODEL_PATH=/chemin/cpsam_v2 pytest -m modele   # avec le vrai modèle (lent)

# API : demande une base Postgres vide, effacée à chaque test
cd api && FLUOCOUNT_TEST_DATABASE_URL=postgresql+psycopg://… pytest

# Site, sur la pile de développement
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db api worker
cd web && npm ci && API_URL=http://localhost:8000 npm run dev

# Installation neuve testée dans un navigateur, sur une pile jetable
(cd web && npx playwright install chromium) && ./scripts/e2e.sh
```

Mesures, hypothèses et limites : [docs/M0.md](docs/M0.md) (analyse), [docs/M1.md](docs/M1.md) (application).

## Licence

Copyright © 2026 Florent Chamault. FluoCount est distribué sous licence [AGPL-3.0](LICENSE) : vous pouvez l'utiliser,
le modifier et le redistribuer. Si vous proposez une version modifiée, même seulement en ligne, vous devez en
fournir le code source à ses utilisateurs.

La détection des cellules repose sur [Cellpose-SAM](https://github.com/MouseLand/cellpose), téléchargé à la
construction et publié sous licence BSD-3-Clause. Ses auteurs précisent que ses modèles sont entraînés sur des données
CC-BY-NC : vérifiez ce point avant un usage commercial.
