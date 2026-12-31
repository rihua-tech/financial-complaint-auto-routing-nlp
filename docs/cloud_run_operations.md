# Financial Complaint Router operations

## Authorized public demonstration

The [public demo](https://complaint-router-q2eotyfsja-ue.a.run.app/) serves
frozen V1 on 11 synthetic examples. The owner authorized public invocation
for the reviewed, rate-limited release. The IAM invoker check remains
enabled. The only exception to the private baseline is an unconditional
service-level `roles/run.invoker` grant to `allUsers`. The image repository
remains private.

Service IAM applies to every reachable revision, including tagged URLs.
Keep all traffic pinned to the verified revision with no traffic tags.
The original rollback revision lacks rate limiting and must stay private.
This release approval does not authorize future releases or production use.

## Private baseline

The service is named `complaint-router`. Its project, region, revision, image
digest and deployment status belong in the private release record. This page
uses placeholders for them. See [Private settings](#private-settings).

* Under the private baseline, HTTPS ingress accepts internet traffic but
  invocation requires authentication and permission. Keep project and service
  policies free of public grants in this state. Protect the private Docker
  repository, local images and build cache independently in both states.
* Deploy only by verified image digest. The image contains the trusted V1
  model. Each process checks the artifact size and SHA-256 before loading it.
  The model version is `v1-4514e7e49e30`.
* Cloud Run uses a dedicated runtime service account with no project roles or
  user-managed keys. Leave the default Compute account without Editor. The
  Google-managed Cloud Run agent handles image retrieval.
* One Uvicorn worker listens on port 8080 with 1 vCPU and 512 MiB. Request-based
  billing, concurrency 10, a 30-second timeout and scaling from zero to one
  instance limit idle cost. [Maximum instances](https://docs.cloud.google.com/run/docs/configuring/max-instances)
  can be briefly exceeded. Startup and shutdown can incur charges. A cold
  start can delay the initial HTML before any browser feedback appears.

## Application controls

The browser loads synthetic examples and waits for **Run prediction**. Slow
API requests show extra feedback after four seconds and time out after 30.
Retries require user action.

| Rolling 60-second window per process | Admissions | Rationale |
| --- | ---: | --- |
| All HTTP traffic except plain `GET /health` | 600 | Room for navigation, catalog requests, assets and revalidation |
| All POSTs, including `/v1/route` | 60 | Enough for five complete tours of the 11 examples each minute |

The smaller window counts against the larger one. Admission happens before
body parsing, so invalid attempts also consume capacity. One lock protects
both queues. At most 660 monotonic timestamps are retained. Expired entries
are discarded on the next applicable admission check. A rejected request
does not extend the wait. HTTP 429 includes `Retry-After` in whole seconds.
The UI honors that delay without automatic resubmission.
The busy homepage is a self-contained HTML 429 with a manual retry link.
API throttling responses remain JSON. Plain `GET /health` stays available,
while a query on that endpoint consumes capacity and is rejected.

A 30-per-visitor rule would require a trusted visitor identity. A socket peer
can be a shared proxy and forwarded headers can contain caller-supplied data.
The application ignores them, stores no visitor IDs and uses shared limits.
One visitor can consume the allowance. Restarts clear counters and each
additional worker or instance has a separate allowance. Bursts, health checks
and rejected requests can still consume resources. These controls cannot
guarantee a spending ceiling or availability.

Only `GET /` ignores referral or tracking parameters. Never put sensitive data
in URLs. The API accepts approved IDs only. The application records minimal
prediction events and sanitized error events, with access logs disabled.
The host can record IP addresses, URLs including queries, user agents, status
and timing. Restrict log access and avoid copying request metadata into tickets.
Unversioned JS, CSS, font and license files use private browser caching with
revalidation. HTML, API responses and errors use `no-store`.

## Spending and monitoring

The project owner confirmed a **$5 monthly budget alert** and a separate
**$5 Cloud Run spend cap** for the public release. Before each future
public release, confirm the project, monthly period,
notification recipients, alert thresholds, Cloud Run coverage and active
cap status in Billing. Check for unexpected traffic, HTTP 429/5xx responses,
instance time and network egress when investigating a cost increase.

* [Budget alerts](https://docs.cloud.google.com/billing/docs/how-to/budgets)
  notify recipients. Reported spend and notifications can lag usage.
* [Spend cap enforcement](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps)
  uses gross estimated costs before credits and savings. Enforcement can lag,
  and overages can still be billed. The cap can pause **all Cloud Run workloads
  in this project** until the monthly reset or an authorized change. It does
  not cap the whole bill. Review registry storage, logging and separately billed
  networking independently. See [Cloud Run billing](https://docs.cloud.google.com/run/docs/configuring/billing-settings).

## Private settings

Create `.env.cloudrun` at the repository root and replace every placeholder.
The existing `.env.*` rule keeps it out of Git, and the deny-by-default ignore
files keep it out of Docker and Google Cloud uploads. It holds identifiers
only. Never add passwords, tokens or keys. Do not paste its values into
issues, pull requests or public documentation.

```text
ROUTER_PROJECT=YOUR_PROJECT_ID
ROUTER_PROJECT_NUMBER=YOUR_PROJECT_NUMBER
ROUTER_REGION=YOUR_REGION
ROUTER_REPOSITORY=YOUR_ARTIFACT_REGISTRY_REPOSITORY
ROUTER_ACCOUNT=YOUR_GOOGLE_ACCOUNT
ROUTER_RUNTIME_NAME=YOUR_RUNTIME_SERVICE_ACCOUNT_NAME
ROUTER_BASELINE_REVISION=YOUR_BASELINE_REVISION
ROUTER_BASELINE_DIGEST=YOUR_BASELINE_IMAGE_DIGEST
```

`ROUTER_RUNTIME_NAME` is the part of the service account address before `@`.
The baseline revision and its `sha256:` digest identify the original private
deployment used for recovery. Run this loader first in every new shell. It
stops on missing, malformed or unreplaced values.

```powershell
$ErrorActionPreference = 'Stop'
git check-ignore -q .env.cloudrun
if ($LASTEXITCODE) { throw '.env.cloudrun must be ignored by Git' }
$settings = @{}
foreach ($line in Get-Content .env.cloudrun) {
    if ($line -match '^\s*(#|$)') { continue }
    $name, $value = $line.Split('=', 2)
    if ($settings.ContainsKey($name)) { throw "Duplicate setting $name" }
    $settings[$name] = "$value".Trim()
}
$rules = @{
    ROUTER_PROJECT = '^[a-z][a-z0-9-]{4,28}[a-z0-9]$'
    ROUTER_PROJECT_NUMBER = '^[0-9]+$'
    ROUTER_REGION = '^[a-z]+-[a-z]+[0-9]+$'
    ROUTER_REPOSITORY = '^[a-z][a-z0-9-]*$'
    ROUTER_ACCOUNT = '^[^@\s]+@[^@\s]+$'
    ROUTER_RUNTIME_NAME = '^[a-z][a-z0-9-]{4,28}[a-z0-9]$'
    ROUTER_BASELINE_REVISION = '^complaint-router-[a-z0-9-]+$'
    ROUTER_BASELINE_DIGEST = '^sha256:[0-9a-f]{64}$'
}
foreach ($name in $rules.Keys) {
    if ($settings[$name] -cnotmatch $rules[$name]) { throw "Set $name in .env.cloudrun" }
}
$service = 'complaint-router'
$project = $settings.ROUTER_PROJECT
$projectNumber = $settings.ROUTER_PROJECT_NUMBER
$region = $settings.ROUTER_REGION
$repo = $settings.ROUTER_REPOSITORY
$account = $settings.ROUTER_ACCOUNT
$runtime = "$($settings.ROUTER_RUNTIME_NAME)@$project.iam.gserviceaccount.com"
$baselineRevision = $settings.ROUTER_BASELINE_REVISION
$baselineDigest = $settings.ROUTER_BASELINE_DIGEST
```

## Private release procedure (future authorization required)

**Steps A–D require a verified private service.** If the demo is public,
obtain authorization to interrupt access and follow [emergency withdrawal](#emergency-withdrawal-of-anonymous-access)
before starting step A. Allow time for IAM propagation. Verify the invoker
check is enabled, no public grants remain and anonymous health and prediction
requests return 401 or 403 on every URL. Confirm authenticated access still
works. Stop if any check fails. Zero normal traffic alone cannot protect a
tagged revision on a public service.

Use PowerShell 5.1 or newer at the repository root, with `complaint-deploy`
activated, a local Linux Docker engine with a manifest descriptor, and the
Google Cloud CLI installed. Use one shell for the sequential blocks. Run each
stage only after its checks pass. Never paste the entire page into a terminal.
Keep the model, images and build cache private. Stop on drift, failed commands,
unexpected grants or ambiguous results. Arrange exclusive release access while
checking and moving traffic. Do not enable missing APIs or create resources
to work around a failed check.

### A. Verify the release and private infrastructure

Use the full SHA approved after review and merge. Local uncommitted work and
the local review image are ineligible. Load the [private settings](#private-settings)
first. These helpers also support recovery.

```powershell
$registry = "$region-docker.pkg.dev"
$image = "$registry/$project/$repo/$service"
$runApi = "https://run.googleapis.com/v2/projects/$project/locations/$region/services/$service"

function Invoke-RouterCloud {
    & gcloud.cmd @args --project=$project --account=$account --quiet
    if ($LASTEXITCODE) { throw 'Google Cloud command failed' }
}
function Invoke-RouterLocal {
    param($Tool)
    & $Tool @args
    if ($LASTEXITCODE) { throw "$Tool failed" }
}
function Get-RouterState {
    param([string]$Revision)
    $uri = $runApi
    if ($Revision) {
        if ($Revision -notmatch '^complaint-router-[a-z0-9-]+$') { throw 'Unexpected revision' }
        $uri += "/revisions/$Revision"
    }
    $token = Invoke-RouterCloud auth print-access-token
    Invoke-RestMethod -Uri $uri -Headers @{Authorization="Bearer $token"} -MaximumRedirection 0
}
function Assert-RouterPrivacy {
    $policy = Invoke-RouterCloud projects get-iam-policy $project --format=json | ConvertFrom-Json
    $registryPolicy = Invoke-RouterCloud artifacts repositories get-iam-policy $repo --location=$region --format=json | ConvertFrom-Json
    $repoInfo = Invoke-RouterCloud artifacts repositories describe $repo --location=$region --format=json | ConvertFrom-Json
    if ($registryPolicy.bindings -or $repoInfo.format -ne 'DOCKER' -or !$repoInfo.dockerConfig.immutableTags) {
        throw 'Check repository privacy and immutability'
    }
    $members = $policy.bindings.members
    if ('allUsers' -in $members -or 'allAuthenticatedUsers' -in $members -or
        "serviceAccount:$runtime" -in $members -or
        "serviceAccount:$projectNumber-compute@developer.gserviceaccount.com" -in $members) {
        throw 'Unexpected project permissions'
    }
    $policy.bindings | Select-Object role, members
}
function Assert-RouterPrivateService {
    $iam = Invoke-RouterCloud run services get-iam-policy $service --region=$region --format=json | ConvertFrom-Json
    if ($iam.bindings -or (Get-RouterState).invokerIamDisabled) { throw 'Check service IAM' }
}
function Assert-RouterDenied([string]$Url) {
    $get = curl.exe -q -sS -o NUL -w '%{http_code}' "$Url/health"
    $post = '{"example_id":"mortgage_01"}' | curl.exe -q -sS -o NUL -w '%{http_code}' -H 'Content-Type: application/json' --data-binary '@-' "$Url/v1/route"
    if ($get -notin '401','403' -or $post -notin '401','403') { throw "Check access at $Url (GET $get, POST $post)" }
}
```

```powershell
if ((Invoke-RouterLocal gcloud.cmd auth list --filter=status:ACTIVE '--format=value(account)') -ne $account -or
    (Invoke-RouterLocal gcloud.cmd config get-value project) -ne $project) { throw 'Wrong account or project' }
$p = Invoke-RouterCloud projects describe $project --format=json | ConvertFrom-Json
if ($p.projectNumber -ne $projectNumber -or $p.parent -or $p.lifecycleState -ne 'ACTIVE') { throw 'Project drift' }
if ((Invoke-RouterCloud billing projects describe $project '--format=value(billingEnabled)') -ne 'True') { throw 'Billing disabled' }
$enabled = Invoke-RouterCloud services list --enabled '--format=value(config.name)'
foreach ($api in 'run.googleapis.com','artifactregistry.googleapis.com','iam.googleapis.com') {
    if ($api -notin $enabled) { throw "Missing API $api" }
}
$identity = Invoke-RouterCloud iam service-accounts describe $runtime --format=json | ConvertFrom-Json
if ($identity.disabled -or $identity.email -ne $runtime) { throw 'Wrong runtime identity' }
if (Invoke-RouterCloud iam service-accounts keys list --iam-account=$runtime --managed-by=user '--format=value(name)') { throw 'User key found' }
$saPolicy = Invoke-RouterCloud iam service-accounts get-iam-policy $runtime --format=json | ConvertFrom-Json
if ($saPolicy.bindings) { throw 'Review runtime account policy' }
Assert-RouterPrivacy
Assert-RouterPrivateService
$before = Get-RouterState
if (!$before.name.EndsWith("/locations/$region/services/$service") -or $before.template.serviceAccount -ne $runtime -or
    $before.reconciling -or $before.terminalCondition.state -ne 'CONDITION_SUCCEEDED' -or
    ($before.trafficStatuses | Where-Object tag)) { throw 'Check region, identity, readiness and existing tags' }
$before.trafficStatuses | Select-Object revision, percent, type
if (!$before.urls -or $before.trafficStatuses.Count -ne 1 -or $before.trafficStatuses[0].percent -ne 100) {
    throw 'Unexpected endpoints or traffic allocation'
}
foreach ($url in $before.urls) { Assert-RouterDenied $url }
```

Confirm the owner and expected Google-managed agents, the region and the
current 100% serving revision. Record that revision and its digest for recovery.
Require no unexpected tags or concurrent releases.

```powershell
$sha = Read-Host 'Approved full release SHA'
if ($sha -cnotmatch '^[0-9a-f]{40}$' -or (Invoke-RouterLocal git remote get-url origin) -ne
    'https://github.com/rihua-tech/financial-complaint-auto-routing-nlp.git') { throw 'Check source' }
Invoke-RouterLocal git fetch --no-tags origin refs/heads/main:refs/remotes/origin/main
function Assert-RouterSource {
    if ((Invoke-RouterLocal git status --porcelain --untracked-files=all) -or
        (Invoke-RouterLocal git rev-parse HEAD) -ne $sha -or
        (Invoke-RouterLocal git rev-parse origin/main) -ne $sha) { throw 'Release source mismatch' }
    $model = 'models/best_tfidf_classifier.joblib'
    if ((Get-Item $model).Length -ne 3392109 -or (Get-FileHash $model -Algorithm SHA256).Hash -ne
        '4514e7e49e305e408e2eaaf296d8607b33e9320547685339eff263e4dda0c94a') { throw 'Model mismatch' }
}
Assert-RouterSource
$env:PYTHONDONTWRITEBYTECODE = '1'
if ($env:PYTHONOPTIMIZE) { throw 'Python assertions must be enabled' }
Invoke-RouterLocal python -m pip check
Invoke-RouterLocal python -m unittest discover -s tests -p 'test_*.py'
Invoke-RouterLocal python -m scripts.verify_v1_parity
```

Require zero mismatches on 6,609 records, 5,092 automatic and 1,517 review.
See [local checks](local_demo.md) for environment and browser setup.

### B. Build, verify locally, then publish privately

Inspect the Dockerfile and deny-by-default ignore files. The only permitted
untracked input is the checksum-verified model. Compare the upload allowlist
and actual container files. Never build on a remote Docker daemon.

```powershell
$files = @('requirements-api.txt','src/inference.py','src/routing_rules.py','src/text_cleaning.py',
    'app/main.py','app/examples.py','app/static/index.html','app/static/styles.css',
    'app/static/app.js','app/static/InterVariable.woff2','app/static/OFL.txt','models/best_tfidf_classifier.joblib')
$upload = Invoke-RouterCloud meta list-files-for-upload | ForEach-Object { $_.Replace('\','/') }
if (Compare-Object ($files + @('Dockerfile','.dockerignore')) $upload -CaseSensitive) { throw 'Unexpected upload set' }
if (Compare-Object (@('**') + @($files | ForEach-Object { "!$_" })) (Get-Content .dockerignore) -CaseSensitive) { throw 'Review Docker context' }
$engine = Invoke-RouterLocal docker context inspect --format '{{.Endpoints.docker.Host}}'
if ($engine -notlike 'npipe:////./pipe/*' -or $env:DOCKER_HOST) { throw 'Verify local Docker Desktop engine' }
$tag = "{0}:git-{1}" -f $image,$sha
if (Invoke-RouterLocal docker image ls --filter "reference=$tag" --format '{{.ID}}') { throw 'Local tag exists' }
$published = Invoke-RouterCloud artifacts docker tags list $image --format=json | ConvertFrom-Json
if ($published | Where-Object { $_.tag -eq "git-$sha" -or $_.tag -eq $tag -or $_.name -like "*/tags/git-$sha" }) { throw 'Remote tag exists' }
Assert-RouterSource
Invoke-RouterLocal docker build --platform=linux/amd64 --provenance=false --tag=$tag .
$manifest = Invoke-RouterLocal docker image inspect $tag --format '{{.Descriptor.digest}}'
if ($manifest -cnotmatch '^sha256:[a-f0-9]{64}$') { throw 'Manifest digest unavailable' }
$pinned = "$image@$manifest"
Invoke-RouterLocal docker image inspect $tag --format '{{.Os}}/{{.Architecture}} {{.Config.User}} {{.Size}}'
```

Require `linux/amd64` and UID 10001. Use the same check locally, on the
authenticated revision and, only after separate authorization, publicly.
Use only loopback or the exact HTTPS service URLs returned by Cloud Run.
Keep tokens in memory. Never follow redirects with tokens.

```powershell
function Test-RouterDemo([string]$Url, [switch]$Authenticated) {
    $mode = if ($Authenticated) { 'private' } else { 'anonymous' }
    @'
import math, requests, shutil, subprocess, sys, time
from pathlib import Path
from app.examples import EXAMPLES
from src.inference import ComplaintRouter

url, mode, account, project = sys.argv[1:]
session = requests.Session()
session.trust_env = False
if mode == 'private':
    assert url.startswith('https://') and url.endswith('.run.app')
    token = subprocess.check_output([shutil.which('gcloud.cmd'), 'auth', 'print-identity-token',
        '--account=' + account, '--project=' + project], text=True).strip()
    session.headers['Authorization'] = 'Bearer ' + token

def check(path, key=None, expected=200):
    r = session.request('GET' if key is None else 'POST', url + path,
        json=None if key is None else {'example_id': key}, timeout=40, allow_redirects=False)
    assert r.status_code == expected, (path, r.status_code)
    return r

for attempt in range(15):
    try:
        health = check('/health').json()
        break
    except requests.ConnectionError:
        if attempt == 14: raise
        time.sleep(1)
assert health == {'status':'ok', 'model_version':'v1-4514e7e49e30'}
for name in ('index.html', 'app.js', 'styles.css', 'InterVariable.woff2'):
    r = check('/' if name == 'index.html' else '/static/' + name)
    assert r.content == Path('app/static', name).read_bytes()
    assert r.headers['X-Frame-Options'] == 'DENY'
for folder in ('models', 'static'):
    check('/' + folder + '/best_tfidf_classifier.joblib', expected=404)
assert len(EXAMPLES) == 11
assert check('/v1/examples').json() == [
    dict(example_id=k, title=t, text=x) for k,(t,x) in EXAMPLES.items()]
router = ComplaintRouter()
auto = 0
for key, (_, text) in EXAMPLES.items():
    local = router.route(text)
    out = check('/v1/route', key).json()
    for field in ('predicted_category','routing_decision','review_reason','top_passed',
                  'margin_passed','model_version','min_top_score','min_score_margin'):
        assert out[field] == getattr(local, field), field
    for field in ('top_score','score_margin'):
        assert math.isclose(out[field], getattr(local,field), abs_tol=1e-12, rel_tol=0), field
    auto += out['routing_decision'] == 'auto_route'
assert auto == 8
print('11 matches, 8 automatic, 3 review')
'@ | python -B - $Url $mode $account $project
    if ($LASTEXITCODE) { throw 'Demo verification failed' }
}

$cid = Invoke-RouterLocal docker run -d --pull=never --platform linux/amd64 --cpus 1 --memory 512m --memory-swap 512m -p 127.0.0.1::8080 $tag
if ($cid -notmatch '^[0-9a-f]{64}$') { throw 'Check temporary container ID' }
try {
    $env:DEMO_PORT = (Invoke-RouterLocal docker port $cid 8080/tcp).Split(':')[-1]
    $actual = Invoke-RouterLocal docker exec $cid find /srv -type f
    if (Compare-Object ($files | ForEach-Object { "/srv/$_" }) $actual -CaseSensitive) { throw 'File list mismatch' }
    foreach ($file in $files) {
        $line = Invoke-RouterLocal docker exec $cid sha256sum "/srv/$file"
        if ($line.Split(' ')[0] -ne (Get-FileHash $file).Hash) { throw "File mismatch $file" }
    }
    Test-RouterDemo "http://127.0.0.1:$env:DEMO_PORT"
    Invoke-RouterLocal python tests/browser_demo.py -v
} finally {
    Invoke-RouterLocal docker rm -f $cid
    Remove-Item Env:DEMO_PORT -ErrorAction SilentlyContinue
}
```

Inspect the image history and layers locally for unapproved files, keys or
data before upload. Keep Docker credential configuration isolated. This
example uses the installed Google Cloud Docker helper and the same local
Docker engine. Only push the checked commit tag, never `latest`.

```powershell
Assert-RouterSource
Assert-RouterPrivacy
$authDir = Join-Path $env:TEMP ("router-docker-" + [guid]::NewGuid())
$null = New-Item -ItemType Directory -Path $authDir
$config = Join-Path $authDir 'config.json'
try {
    @{credHelpers=@{$registry='gcloud'}} | ConvertTo-Json | Set-Content -Encoding ASCII $config
    $current = Invoke-RouterLocal docker --config $authDir --host $engine image inspect $tag --format '{{.Descriptor.digest}}'
    if ($current -ne $manifest) { throw 'Image changed' }
    Invoke-RouterLocal docker --config $authDir --host $engine push $tag
} finally {
    Remove-Item -LiteralPath $config -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $authDir
}
$remote = Invoke-RouterCloud artifacts docker images describe $tag '--format=value(image_summary.digest)'
if ($remote -ne $manifest) { throw 'Registry digest mismatch' }
$pinned
```

### C. Deploy privately with zero normal traffic

Keep the existing revision serving while testing a temporary authenticated
tag. Use the image only. Do not use Cloud Build, `--source` or a public grant.
Stop if other tags or releases have appeared.

```powershell
Assert-RouterPrivacy
Assert-RouterPrivateService
if ((Get-RouterState).etag -ne $before.etag) { throw 'Service changed during release' }
$reviewTag = 'verify-' + $sha.Substring(0,12)
Invoke-RouterCloud run deploy $service --region=$region --image=$pinned --service-account=$runtime `
    --no-allow-unauthenticated --invoker-iam-check --no-traffic --tag=$reviewTag `
    --cpu=1 --memory=512Mi --cpu-throttling --no-cpu-boost --concurrency=10 `
    --min=0 --max=1 --min-instances=0 --max-instances=1 --timeout=30s --port=8080
```

### D. Verify, then promote the named private revision

```powershell
function Assert-RouterRevision([string]$Name, [string]$Image) {
    $state = Get-RouterState
    $rev = Get-RouterState $Name
    $ready = $rev.conditions | Where-Object { $_.type -eq 'Ready' -and $_.state -eq 'CONDITION_SUCCEEDED' }
    $c = $rev.containers[0]
    if (!$ready -or $state.terminalCondition.state -ne 'CONDITION_SUCCEEDED' -or $state.reconciling -or
        $state.invokerIamDisabled -or $rev.containers.Count -ne 1 -or $c.image -ne $Image -or
        $rev.serviceAccount -ne $runtime -or $rev.timeout -ne '30s' -or $rev.maxInstanceRequestConcurrency -ne 10 -or
        $c.resources.limits.cpu -ne '1' -or $c.resources.limits.memory -ne '512Mi' -or !$c.resources.cpuIdle -or
        $c.ports[0].containerPort -ne 8080) { throw 'Check revision, IAM and settings' }
    foreach ($item in $state,$rev) {
        if ([int]$item.scaling.minInstanceCount -ne 0 -or $item.scaling.maxInstanceCount -ne 1) { throw 'Scaling mismatch' }
    }
}
function Assert-RouterTraffic([string]$Name) {
    $live = @((Get-RouterState).trafficStatuses | Where-Object { $_.percent -gt 0 })
    if ($live.Count -ne 1 -or $live[0].revision -ne $Name -or $live[0].percent -ne 100) { throw 'Traffic mismatch' }
}
$state = Get-RouterState
$target = @($state.trafficStatuses | Where-Object { $_.tag -eq $reviewTag })
if ($target.Count -ne 1 -or !$target[0].uri -or $target[0].percent -or
    $state.latestCreatedRevision -ne $state.latestReadyRevision -or
    !$state.latestReadyRevision.EndsWith('/' + $target[0].revision)) { throw 'Check tagged revision' }
$candidate = $target[0].revision
Assert-RouterPrivateService
Assert-RouterRevision $candidate $pinned
Assert-RouterTraffic $before.trafficStatuses[0].revision
Assert-RouterDenied $target[0].uri
Test-RouterDemo $target[0].uri -Authenticated
```

Confirm that the previous revision still serves normal traffic. Review
the tagged revision's logs as described below. After approval, pin 100%
to the verified revision and remove the temporary tag.

```powershell
if ((Get-RouterState).etag -ne $state.etag) { throw 'Service changed since verification' }
Invoke-RouterCloud run services update-traffic $service --region=$region --to-revisions="$candidate=100" --remove-tags=$reviewTag
Assert-RouterTraffic $candidate
Assert-RouterRevision $candidate $pinned
Assert-RouterPrivateService
Assert-RouterPrivacy
foreach ($url in (Get-RouterState).urls) { Assert-RouterDenied $url }
Test-RouterDemo (Get-RouterState).uri -Authenticated
```

Open the authorized UI from the same shell via
`gcloud run services proxy $service --project=$project --region=$region --port=8058`
and visit `http://127.0.0.1:8058/`. Check the disclosure, manual run and reset.
Stop the proxy with Ctrl+C. In Logs Explorer select the target project and
filter to this release, allowing for ingestion delay.

```text
resource.type="cloud_run_revision"
resource.labels.service_name="complaint-router"
resource.labels.location="REPLACE_WITH_REGION"
resource.labels.revision_name="REPLACE_WITH_VERIFIED_REVISION"
```

Require successful prediction events with only `event`, `outcome`, `status`,
`latency_ms` and `model_version`. Review sanitized error events and unexpected
5xx responses. Check for absent request bodies, query values, identifiers,
authorization data and raw traces in application logs. Distinguish platform
request metadata. Record the SHA, digest, revision, traffic, access results
and aggregate counts without copying log payloads.

### E. Public release requires separate explicit owner authorization

**Stop after private verification.** The following change is outside private
release approval. Obtain explicit owner approval for this service, revision
and public access window. Require a reviewed rate-limited revision, no
traffic tags, no pending changes and a tested withdrawal plan. Verify the
$5 alert and $5 Cloud Run spend cap as described above. Obtain acknowledgment
of delayed enforcement, overspend, residual storage, egress and logging costs.
If policy disallows public principals, stop. Never disable the IAM check,
grant project-wide access, or change repository permissions.

Run in the verified release context. The sole exception to the private
baseline is an unconditional service-level Cloud Run Invoker grant.
The IAM policy covers **all revisions** reachable through this service.

```powershell
if ((Read-Host 'Enter the separately authorized public revision') -cne $candidate -or
    !$candidate -or $candidate -eq $baselineRevision -or
    ((Get-RouterState).trafficStatuses | Where-Object tag)) { throw 'Stop public release' }
Assert-RouterSource
Assert-RouterRevision $candidate $pinned
Assert-RouterTraffic $candidate
Assert-RouterPrivacy
Assert-RouterPrivateService
Invoke-RouterCloud run services add-iam-policy-binding $service --region=$region --member=allUsers --role=roles/run.invoker --condition=None
Invoke-RouterCloud run services get-iam-policy $service --region=$region
Assert-RouterPrivacy
Assert-RouterRevision $candidate $pinned
Test-RouterDemo (Get-RouterState).uri
```

Verify only the intended service binding changed. Check the alternate HTTPS
URL in a signed-out browser, including a manual prediction. Confirm the
registry is still private and monitor traffic, costs and sanitized logs.
On failed verification, excess usage or end of the authorized window, use
the authorized withdrawal procedure below and require anonymous rejection.


## Emergency withdrawal of anonymous access

Use this procedure only with authorization for incident response, a return
to private operation or rollback. Complete it before directing any traffic
to the original revision. A successful IAM update alone does not confirm
withdrawal. Repeat the access checks after propagation if results differ
across URLs or requests.
Load the [private settings](#private-settings) first.
Verify the account, project number and service before making changes.
Inspect project, inherited and service-level permissions. If a broad grant
exists outside the service, escalate it to the project owner. Do not modify
unrelated IAM policies. Re-enable the invoker check if disabled.

```powershell
gcloud auth list --filter=status:ACTIVE
gcloud projects describe $project --project=$project --format='value(projectNumber)'
gcloud projects get-iam-policy $project --project=$project
gcloud run services describe $service --project=$project --region=$region
gcloud run services get-iam-policy $service --project=$project --region=$region
gcloud run services update $service --project=$project --region=$region --invoker-iam-check
```

Run only the matching removal for an observed, unconditional service-level
Invoker grant. Review conditional bindings and other roles separately.

```powershell
gcloud run services remove-iam-policy-binding $service --project=$project --region=$region --member=allUsers --role=roles/run.invoker --condition=None
gcloud run services remove-iam-policy-binding $service --project=$project --region=$region --member=allAuthenticatedUsers --role=roles/run.invoker --condition=None
```

Re-read both policies and service settings. Verify every current service URL
without credentials after propagation. Require 401 or 403 for both requests.
The example reads the current URLs, including tagged ones, from the service.

```powershell
$live = gcloud run services describe $service --project=$project --region=$region --format=json | ConvertFrom-Json
$aliases = $live.metadata.annotations.'run.googleapis.com/urls'
if (!$aliases -or !$live.status.url) { throw 'Service URLs unavailable' }
$aliases = $aliases | ConvertFrom-Json
$urls = @($aliases) + $live.status.url + @($live.status.traffic.url) | Where-Object { $_ } | Sort-Object -Unique
foreach ($url in $urls) {
    $get = curl.exe -q -sS -o NUL -w '%{http_code}' "$url/health"
    $post = '{"example_id":"mortgage_01"}' | curl.exe -q -sS -o NUL -w '%{http_code}' -H 'Content-Type: application/json' --data-binary '@-' "$url/v1/route"
    if ($get -notin '401','403' -or $post -notin '401','403') {
        throw "Check access at $url (GET $get, POST $post)"
    }
}
```

An anonymous check cannot detect a grant to all authenticated users.
Confirm that neither public principal has invocation rights. Verify an
authorized user can still reach health and predict through a local
authenticated proxy. Keep tokens out of logs and shell history.

## Authorized rollback

**Withdraw anonymous access and verify denial before routing any traffic to
the original private revision.** It lacks rate limiting. Traffic changes
do not restore service IAM. Keep the service private during recovery.
Use the private settings and the function definitions from A and D in the
same shell. Check for unexpected revision tags. Run the
withdrawal checks on every URL and inspect inherited permissions first.

```powershell
$previous = $baselineRevision
$baselineImage = "$image@$baselineDigest"
Assert-RouterPrivacy
Assert-RouterPrivateService
Assert-RouterRevision $previous $baselineImage
foreach ($url in (Get-RouterState).urls) { Assert-RouterDenied $url }
gcloud run revisions describe $previous --project=$project --region=$region
# Only after checking the revision and obtaining rollback authorization
Invoke-RouterCloud run services update-traffic $service --region=$region --to-revisions="${previous}=100"
Assert-RouterTraffic $previous
foreach ($url in (Get-RouterState).urls) { Assert-RouterDenied $url }
gcloud run services describe $service --project=$project --region=$region
```

Confirm traffic, scaling, authentication, model version, all 11 synthetic
predictions and sanitized logs against the matching source revision. Keep
the prior image private for recovery.

### Returning to latest-revision routing

A named 100% traffic pin can persist through later deployments. A newly
created revision can be Ready while receiving no normal traffic. Use C and
D to privately test and explicitly promote a replacement. Leaving it pinned
is valid. To resume following the latest revision, obtain separate routing
approval, exclude concurrent deployments and use the verified replacement
name and digest from the release record. Never derive approval from the
current latest pointer. Stop if latest created, latest ready, the verified
replacement and the currently served revision disagree.

```powershell
$verified = Read-Host 'Previously tested and promoted replacement revision'
$verifiedDigest = Read-Host 'Previously verified SHA256 digest including sha256 prefix'
if (!$verified -or $verified -eq $baselineRevision -or
    $verifiedDigest -cnotmatch '^sha256:[0-9a-f]{64}$') { throw 'Invalid recovery target' }
Assert-RouterPrivateService
Assert-RouterRevision $verified "$image@$verifiedDigest"
Assert-RouterTraffic $verified
$state = Get-RouterState
if ($state.latestReadyRevision -ne $state.latestCreatedRevision -or
    !$state.latestReadyRevision.EndsWith('/' + $verified) -or
    ($state.trafficStatuses | Where-Object tag)) { throw 'Latest not verified' }
Invoke-RouterCloud run services update-traffic $service --region=$region --to-latest
Assert-RouterTraffic $verified
(Get-RouterState).trafficStatuses | Select-Object revision, type, percent
```

Require the latest allocation type and 100% on the verified revision. Repeat
private access and functional checks. Continue using zero-traffic deployments
for future candidates. See [Cloud Run traffic migration](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration)
and [service-level public access](https://docs.cloud.google.com/run/docs/authenticating/public).
