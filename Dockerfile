FROM python:3.11.15-slim-bookworm@sha256:d29f48a31a8b408ed19272ca1e7b10ebae13b240a27e862d3d4217c528e2e0c3

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY requirements-api.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements-api.txt \
    && python -m pip check \
    && useradd --system --no-create-home --uid 10001 router

COPY src/inference.py src/routing_rules.py src/text_cleaning.py src/
COPY app/main.py app/examples.py app/
COPY app/static/index.html app/static/styles.css app/static/app.js app/static/InterVariable.woff2 app/static/OFL.txt app/static/
# Local, Git-ignored artifact. No network fetch or alternate model at startup.
COPY models/best_tfidf_classifier.joblib models/
USER 10001
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --no-access-log --no-server-header"]
