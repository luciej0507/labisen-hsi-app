# Image du serveur MLflow (suivi des entraînements).
# Elle ne contient que MLflow : pas de torch, donc elle est assez légère.

# Linux minimal avec Python 3.12
FROM python:3.12-slim

# Même version de MLflow que dans requirements-ml.txt (celle du worker).
# Le serveur et le worker doivent avoir la même version.
RUN pip install --no-cache-dir mlflow==3.14.0

# Dossier de travail (la base et les artefacts seront dedans, via un volume)
WORKDIR /mlflow

# MLflow écoute sur le port 5000
EXPOSE 5000

# La commande de démarrage est donnée dans docker-compose.yml