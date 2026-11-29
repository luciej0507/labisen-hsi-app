# Image de l'application Streamlit (sans torch ni mlflow, donc légère).
# Plus tard, on ajoutera ici une deuxième image pour le worker.

# 1. Point de départ : un Linux minimal avec Python 3.12
#    (même version que dans la CI GitHub)
FROM python:3.12-slim

# 2. Réglages Python pour Docker :
#    - les messages s'affichent tout de suite dans "docker logs"
#    - pas de fichiers .pyc inutiles
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# 3. Dossier de travail dans l'image : tout se passera dans /app
WORKDIR /app

# 4. On copie d'abord SEULEMENT requirements.txt, puis on installe.
#    Astuce : Docker garde cette étape en mémoire. Tant que requirements.txt
#    ne change pas, il ne réinstalle pas tout à chaque modification du code.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 5. On copie ensuite le reste du projet (sauf ce qui est dans .dockerignore)
COPY . .

# 6. Streamlit écoute sur le port 8501
EXPOSE 8501

# 7. Commande lancée au démarrage du container.
#    --server.address=0.0.0.0 : indispensable, sinon Streamlit n'est pas
#    joignable depuis l'extérieur du container.
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501"]