# Frozen V1 demo — local development

Portfolio demonstration using synthetic examples. Not intended for real complaint handling.

## Environment and offline checks

Run from the repository root. Create the environment once, or activate the existing one.

```powershell
conda create -n complaint-deploy python=3.11.15 pip
conda activate complaint-deploy
python -m pip install -r requirements-dev.txt
python -m pip check
python -m compileall -q src app scripts tests
python -m unittest discover -s tests -p "test_*.py"
```

The tests use synthetic fixtures and work without models, datasets or credentials.
CI also installs the original `requirements.txt` to keep the existing research import checks.

## Private local verification

The demo requires only `models/best_tfidf_classifier.joblib`. The full local
acceptance check also requires `data/processed/cfpb_complaints_2024_cleaned.csv`
and `models/v1_v2_2024_comparison/final_test_outputs.npz`. Keep all three
outside Git. Never change a digest to accept different bytes.

```powershell
python -m scripts.verify_v1_parity
```

The verifier checks the artifact sizes and fingerprints from the
[original protocol](../reports/2025_validation_protocol.md) and
[Notebook 11](../notebooks/11_v2_2025_retrospective_comparison.ipynb).
It reproduces the ordered fold from Notebook 05, including an aggregate check on
the ordered row positions. The archive from Notebook 10 contains a later frozen
reproduction. Notebook 05 did not export its original predictions.

The batch path scores the original cleaned strings and reconstructs Notebook
05's first-maximum labels, sorted top two scores and positive-margin threshold
mask independently of serving. Review reasons are reconstructed from these
signals. The deployment path processes one example at a time using the frozen
routing rules. Float64 comparisons use absolute tolerance
1e-12 with no relative tolerance. The saved score arrays must match exactly
after casting to their original float32 precision. All labels, routing flags
and review reasons must agree exactly. Only aggregates are printed. A nonzero
exit means verification failed.

## Run locally

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8057 --no-access-log
```

Alternatively, build with the local Docker engine. The image contains the trusted
Git-ignored V1 artifact. Keep the image and its build cache private. No model is
downloaded at startup.

```powershell
docker build -t complaint-router:v1-local .
docker run -d --name complaint-router-57 -p 127.0.0.1:8057:8080 --cpus 1 --memory 512m --memory-swap 512m complaint-router:v1-local
```

Open [the local demo](http://localhost:8057/). The container listens on
`PORT` (default 8080). Use `docker stop complaint-router-57` and
`docker start complaint-router-57` for an existing container. A rebuilt image
requires a new container.

## Local browser regression tests (PowerShell)

Run from the repository root with Docker running. These four Playwright tests
use the live demo and are separate from CI's `test_*.py` suite. Reuse the
existing environment and container. Skip `docker start` if it is already running.

```powershell
conda activate complaint-deploy
python -c "import playwright.sync_api"
docker start complaint-router-57
Invoke-RestMethod http://localhost:8057/health
python tests/browser_demo.py -v
```

Wait for `status` to be `ok` and a model version to appear before testing.
If the connection fails during startup, retry the health check. For a persistent
failure, check `docker ps -a --filter name=complaint-router-57` and
`docker logs --tail 20 complaint-router-57`. A missing Python import means
you should check the active environment with `conda info --envs`.

If Playwright reports that the executable does not exist, its expected browser
revision may differ from the installed one. Check `$env:CHROMIUM_PATH` for a
stale override. List existing Playwright browsers before considering a download.
Use the actual cache directory if your installation uses a custom location.

```powershell
$cache = Join-Path $env:LOCALAPPDATA 'ms-playwright'
if ($env:PLAYWRIGHT_BROWSERS_PATH -and $env:PLAYWRIGHT_BROWSERS_PATH -ne '0') {
    $cache = $env:PLAYWRIGHT_BROWSERS_PATH
}
$browsers = @(Get-ChildItem -LiteralPath $cache -File -Recurse |
    Where-Object { $_.Name -in 'chrome.exe', 'chrome-headless-shell.exe', 'headless_shell.exe' } |
    Sort-Object LastWriteTime -Descending)
$browsers | Select-Object FullName
```

Choose a trusted installed Chromium executable from the list. This example
tries the first entry. If launch fails, try another listed index or set
`$browser` to the full path of a known compatible executable. The override
lasts only for the test run in this PowerShell session.

```powershell
if (!$browsers.Count) { throw 'Check the Chromium cache location.' }
$browser = $browsers[0].FullName
$previous = $env:CHROMIUM_PATH
try {
    $env:CHROMIUM_PATH = $browser
    python tests/browser_demo.py -v
} finally {
    if ($null -eq $previous) {
        Remove-Item Env:CHROMIUM_PATH -ErrorAction SilentlyContinue
    } else {
        $env:CHROMIUM_PATH = $previous
    }
}
```

## API contract

- `GET /health` reports startup readiness and the fingerprint-derived model version.
- `GET /v1/examples` returns the synthetic catalog. Each entry has an ID, title and text.
- `POST /v1/route` accepts only JSON such as `{"example_id":"mortgage_01"}`.
  The entire body is limited to 512 bytes. Free text, extra fields and unknown IDs are rejected.
- `GET /openapi.json` provides the machine-readable schema.

Each request runs inference on the server's selected example. The response includes
a suggested product, routing recommendation, review reason, score and margin,
inclusive minimums, pass flags, model version and interpretation. The SVM signals
are uncalibrated. No recommendation enters an operational queue.

The container disables access logs. Prediction logs contain only event, outcome,
status, latency and model version on success. A failed prediction emits one
JSON error with severity, event, status, a safe exception type and model version.
Use synthetic examples exclusively. Cloud
logging, upload filtering and external access controls require separate validation.
