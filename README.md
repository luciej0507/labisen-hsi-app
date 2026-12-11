# Application HSI (ISEN / LabISEN)

Application web pour gérer des datasets hyperspectraux et lancer des entraînements.
Elle fonctionne avec Docker : une seule commande démarre tout.

## Comment ça marche

L'application est composée de cinq parties, appelées "containers" :

| Container | À quoi il sert |
|---|---|
| `spectralab_streamlit` | Le site web (http://localhost:8501) |
| `spectralab_worker` | Fait les calculs lourds (patching, entraînement) avec les GPU |
| `spectralab_mlflow` | Garde l'historique des entraînements (http://localhost:5000) |
| `spectralab_mongo` | La base de données (comptes, liste des calculs à faire) |
| `spectralab_api` | L'API d'inférence : calcule le score d'anomalie d'un patch avec un modèle MLflow (http://localhost:8000/docs) |

Le site ne fait aucun calcul : il dépose une demande dans la base. Le worker la lit et lance le calcul.
L'API, elle, répond tout de suite : elle garde le modèle en mémoire et renvoie le score d'un patch.

## L'API d'inférence

Pour tester l'API depuis le serveur, ouvrir http://localhost:8000/docs, choisir `POST /predire_patch`,
cliquer sur "Try it out" et remplir la demande :

- `run_id` : l'identifiant du run MLflow (visible dans l'interface MLflow)
- `dataset` : le chemin du dataset, dans le dossier `DATASETS_PATH`
- `format_patches` : par exemple `w1_h100_sl1_sc80`
- `split` et `fraction` : par exemple `test` et `100`
- `index` : le numéro de la ligne du patch dans le CSV
- `seuil` : le seuil de décision (le patch est "ANORMAL" si son score est supérieur ou égal)

La première demande est plus longue : l'API charge le modèle et le CSV. Les suivantes sont rapides.
Le GPU utilisé se règle avec `API_GPU` dans le `.env`.

## Prérequis

- Docker et Docker Compose
- Pour utiliser les GPU : le NVIDIA Container Toolkit. Pour vérifier qu'il fonctionne : `docker run --rm --gpus all ubuntu nvidia-smi` doit afficher les GPU.

## Installation

### 1. Récupérer le code

```bash
git clone https://github.com/luciej0507/labisen-hsi-app.git
cd labisen-hsi-app
```

### 2. Configurer le fichier `.env`

```bash
cp .env.example .env
```

Puis ouvrir `.env` et renseigner ces quatre lignes :

- `MONGO_DB_NAME` : le nom de la base de données.
- `DATASETS_PATH` : le dossier du serveur qui contient les datasets.
- `DONNEES_APP_PATH` : le dossier du projet sur le serveur (celui qui contient `entrainements/` et `suivi_patching/`).
- `MLFLOW_URL_PUBLIQUE` : l'adresse de MLflow ouverte dans le navigateur, par exemple `http://nom-du-serveur:5000`.

Les autres lignes du fichier sont déjà réglées par Docker, il n'y a rien à faire.

### 3. Démarrer

```bash
docker compose up -d --build
```

La première fois, c'est long (plusieurs Go à télécharger). Ensuite, c'est rapide.

Pour vérifier que tout tourne :

```bash
docker compose ps
```

Les quatre containers doivent être "Up" (et `mongo` et `mlflow` "healthy").

### 4. Créer le compte administrateur (une seule fois)

```bash
docker compose exec streamlit python scripts/init_admin.py
```

Le script demande un nom d'utilisateur et un mot de passe.

### 5. Ouvrir le site

Aller sur http://localhost:8501. Si le serveur est distant, remplacer `localhost` par le nom du serveur, ou utiliser une redirection de port SSH ou VS Code.

## Commandes utiles

```bash
# Démarrer, ou appliquer un changement
docker compose up -d --build

# Voir l'état des containers
docker compose ps

# Lire les messages d'un container (Ctrl+C pour quitter)
docker compose logs -f worker

# Redémarrer un container
docker compose restart streamlit

# Tout arrêter (les données sont conservées)
docker compose down
```

## À retenir

- **Ne jamais écrire `docker compose down -v`** : cela supprime la base de données.
- **Après une modification du code,** refaire `docker compose up -d --build`.
- **Ne pas relancer le worker pendant un entraînement :** le calcul serait interrompu.
- **Un seul worker à la fois.** Si un `python worker.py` tourne encore à la main, l'arrêter avant.
- **Ne pas ajouter de ligne `user:` dans `docker-compose.yml`.** Docker fonctionne ici en mode "rootless" : les containers utilisent déjà les droits de la personne qui l'a lancé.

## Sauvegarder la base de données

```bash
# À faire une seule fois
chmod +x backup_mongo.sh restore_mongo.sh

# Sauvegarder (crée le dossier dump_mongo)
./backup_mongo.sh

# Restaurer depuis dump_mongo
./restore_mongo.sh
```

## Développer sur sa machine (sans Docker pour le code)

On peut ne garder que la base de données dans Docker, et lancer le reste avec Python.

```bash
# 1. Environnement Python
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements-dev.txt

# 2. Base de données seule
docker compose up -d mongo

# 3. Compte administrateur (une seule fois)
python scripts/init_admin.py

# 4. Site
streamlit run app.py
```

Dans le `.env`, garder `MONGO_URI=mongodb://localhost:27017`.

Pour lancer aussi le worker, sur une machine avec GPU :

```bash
pip install -r requirements-ml.txt
python worker.py
```

Pour lancer les tests :

```bash
python -m pytest -q --cov=modules
```

## Vérification automatique

À chaque push sur GitHub, les tests sont lancés et les images Docker sont construites pour vérifier qu'elles fonctionnent. Le détail est dans `docs/ci.md`.