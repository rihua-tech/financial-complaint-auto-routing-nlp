FROM python:3.11.18-slim-trixie@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY --chmod=0444 requirements-api.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements-api.txt \
    && python -m pip check \
    && python -m pip uninstall -y wheel setuptools pip \
    && rm -rf /usr/local/lib/python3.11/ensurepip \
    && useradd --system --no-create-home --uid 10001 router

COPY --chmod=0444 src/inference.py src/routing_rules.py src/text_cleaning.py src/
COPY --chmod=0444 app/main.py app/examples.py app/
COPY --chmod=0444 app/static/index.html app/static/styles.css app/static/app.js app/static/InterVariable.woff2 app/static/OFL.txt app/static/
# Local, Git-ignored artifact. No network fetch or alternate model at startup.
COPY --chmod=0444 models/best_tfidf_classifier.joblib models/
# COPY can apply the file mode to newly created directories too.
RUN chmod 0555 src app app/static models
USER 10001
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --no-proxy-headers --no-access-log --no-server-header"]
