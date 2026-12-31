# Financial Complaint Auto-Routing with NLP

<a name="project-overview"></a><a name="business-problem-and-workflow"></a>

A complaint sent to the wrong product team can delay resolution. This project classifies financial complaints into eight product categories and flags uncertain predictions for human review.

**[Live Demo](https://complaint-router-q2eotyfsja-ue.a.run.app/)** · [Case Study](https://rihua.dev/projects/financial-complaint-auto-routing-nlp) · [Model Card](reports/model_card.md) · [System Design](docs/system_design.md)

The public demo runs **V1 (TF-IDF + Linear SVM)** on 11 synthetic examples. The first request after an idle period may take longer while Cloud Run starts. The demo is not approved for production use.

[![CI](https://github.com/rihua-tech/financial-complaint-auto-routing-nlp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rihua-tech/financial-complaint-auto-routing-nlp/actions/workflows/ci.yml)

<a name="evaluation-at-a-glance"></a><a name="temporal-validation"></a>

## Key Results

These results come from offline tests of frozen V1 on public complaints from the Consumer Financial Protection Bureau (CFPB). They exclude live demo requests.

| V1 evaluation | Records | Overall accuracy | Macro F1 | Auto-routing coverage | Routed accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2024 internal test | 6,609 | 87.12% | 0.7671 | 77.05% | 95.03% |
| 2025 primary out-of-time test | 30,156 | 83.15% | 0.7527 | 72.51% | 92.03% |

**Coverage** is the share of complaints recommended for automatic routing. **Routed accuracy** is the percentage of those recommendations that were correct. It excludes human review cases. **Overall accuracy** counts every complaint.

**Performance declined in 2025.** V1 recommended automatic routing less often, yet the error rate among those recommendations rose from 4.97% to 7.97%.

<details>
<summary>Evaluation cohorts and sensitivity results</summary>

In 2024, the policy recommended 5,092 automatic routes and 1,517 human reviews. Of the automatic routes, 253 were incorrect (4.97%). The review rate was 22.95%.

The primary 2025 cohort excludes normalized texts seen in either 2024 partition, drops entire groups with conflicting labels and keeps one row per repeated text. A secondary cohort retained repeats and cross-year overlap. Its more favorable results serve only as a sensitivity check.

| 2025 secondary cohort | Macro F1 | Coverage | Routed accuracy | Misroute rate |
| ---: | ---: | ---: | ---: | ---: |
| 49,225 records | 0.7569 | 78.09% | 94.24% | 5.76% |

[2025 validation protocol](reports/2025_validation_protocol.md) · [Full temporal evaluation](reports/2025_holdout_results.md)

</details>

<a name="project-status"></a>

## Try the Demo

Select an example and click **Run prediction**. The server runs fresh inference and displays the predicted category, decision score, margin and recommendation.

- **Escrow payment increase** passes both thresholds and receives an **Auto-Route** recommendation.
- **Card on a credit report** passes the top-score check, but the two leading scores are too close. V1 recommends **Human Review**.

The demo accepts only preset example IDs. It never forwards complaints or creates review cases.

## Architecture

```mermaid
flowchart TD
    Browser["Browser · Select example"] -->|"POST /v1/route"| Service["Google Cloud Run · FastAPI in Docker"]
    Service --> Text["Look up synthetic example and preprocess text"]
    Text --> Model["TF-IDF → Linear SVM"]
    Model --> Policy{"Both thresholds met?"}
    Policy -->|Yes| Auto["Auto-Route"]
    Policy -->|No| Review["Human Review"]
    Auto --> Result["Browser · Show recommendation"]
    Review --> Result
```

One FastAPI application serves the interface and prediction API. It looks up the selected text, removes URLs, normalizes whitespace and applies the frozen pipeline. The routing policy uses the same class order and thresholds as the offline reference.

[Serving architecture](docs/system_design.md#public-demo-architecture) · [Offline research architecture](assets/architecture-overview.png)

<a name="tech-stack"></a>

## Engineering and Verification

- **Deployment** — A non-root Docker container runs on Google Cloud Run with 1 vCPU and 512 MiB of memory. The service scales to zero when idle. A private repository in Artifact Registry holds the image and its bundled V1 model. At startup, the app verifies the model's size and SHA-256 checksum before loading it.
- **Request controls** — FastAPI rejects free text and unknown IDs. Visitors share a limit of 600 requests per process per rolling minute, including up to 60 POSTs. Plain health checks are exempt. Prediction logs omit complaint text and visitor identifiers.
- **Automated tests** — GitHub Actions runs 66 unit tests covering ingestion, inference, routing and API behavior. A separate local suite of 11 browser tests checks interaction, accessibility and recovery from failures.
- **Prediction parity** — The offline verifier found zero label or routing mismatches across 6,609 reference records. All 11 public examples also matched local predictions, including scores.

[Dockerfile](Dockerfile) · [Local demo and tests](docs/local_demo.md) · [Parity verifier](scripts/verify_v1_parity.py) · [Cloud Run operations](docs/cloud_run_operations.md)

<a name="technical-approach"></a><a name="leakage-safe-evaluation"></a>

## Data Quality and Model Development

**3,876 of 9,840 original test rows (39.39%)** shared normalized text with training. That overlap invalidated the original evaluation.

The [2024 sample](docs/data_ingestion.md) contained 50,000 public CFPB narratives, balanced across months and stratified by day. Within the eight selected categories, removing conflicting-label groups and repeated same-label texts left **33,042 records**.

A group-aware split assigned 26,433 records to development and 6,609 to the final test, with **zero normalized-text overlap**. Exact matching can still miss paraphrases.

<details>
<summary>Classical baselines and model selection</summary>

Five-fold stratified group cross-validation kept normalized texts together. Each fold learned its own TF-IDF vocabulary from training rows. Macro F1 gave each category equal weight despite class imbalance.

| TF-IDF classifier | Class weighting | Mean development Macro F1 |
| --- | --- | ---: |
| Logistic regression | Balanced | 0.7430 |
| Multinomial Naive Bayes | Default class priors | 0.3519 |
| Linear SVM | Balanced | **0.7687** |

All three pipelines used unigrams and bigrams, a minimum document frequency of two and up to 50,000 features. These were fixed baseline configurations without exhaustive hyperparameter tuning.

[Baseline notebook](notebooks/04_sklearn_baseline_model.ipynb) · [Results summary](reports/results_summary.md) · [V1 confusion matrix](reports/figures/confusion_matrix.png)

</details>

## Human-in-the-Loop Routing

V1 recommends automatic routing only when both conditions hold.

- Top decision score **≥ 0.08**
- Margin between the two highest scores **≥ 0.73**

Ties, invalid or non-finite scores and failed thresholds trigger human review. SVM scores are uncalibrated and cannot be read as probabilities.

Threshold selection used only out-of-fold predictions from development data. The policy maximized coverage among tested pairs meeting a 5% misroute ceiling and a 5% coverage floor. The 5% ceiling was a research assumption and **did not generalize to the primary 2025 cohort**.

In the primary 2025 evaluation, **7.97%** of automatic routes were incorrect. Grouping those recommendations by **actual product category** revealed a **23.56%** misroute rate among 2,733 automatically routed debt collection complaints. High-volume categories carry more weight in the overall rate, which can hide elevated risk elsewhere. A next step is to test category-specific review rules using signals available at prediction time.

[Routing analysis](reports/figures/routing_decision_score_summary.png) · [Category results](reports/2025_holdout_results.md#2025-category-level-routing) · [Error analysis](reports/error_analysis.md)

## Version 1 vs. Version 2

**V1 powers the demo because its smaller footprint, lower local CPU latency and simpler dependencies suit a lightweight service.** The scikit-learn pipeline runs without the PyTorch and Transformers stack required by the offline DistilBERT challenger.

| Evidence | V1 · TF-IDF + Linear SVM | V2 · DistilBERT |
| --- | ---: | ---: |
| Serialized model size | 3.23 MiB | 256.35 MiB |
| Local CPU median latency per record | 1.31 ms | 36.52 ms |
| 2024 Macro F1 | 0.7671 | 0.7949 |
| 2024 coverage | 77.05% | 81.77% |
| 2024 misroute rate | 4.97% | 5.24% |
| 2025 primary Macro F1 | 0.7527 | 0.7620 |
| 2025 primary coverage | 72.51% | 75.71% |
| 2025 primary misroute rate | 7.97% | 8.26% |
| Deployment status | Public demo | Offline challenger |

Local CPU timings measure single-record inference after warm-up, excluding model loading. They include V2 tokenization and do not measure Cloud Run response times.

V2 achieved higher Macro F1 and broader coverage in both periods. Each policy selected a different subset for automatic routing, so the misroute rates cannot establish which model would be safer at equal coverage.

The shared 2024 benchmark was already known when V2 was evaluated. The 2025 comparison was retrospective because V1 had already been tested on that sample. Independent promotion evidence requires an untouched future period.

[2024 comparison and timing method](reports/v1_v2_2024_comparison.md) · [2025 comparison](reports/v2_2025_retrospective_results.md) · [Comparison figure](reports/figures/v1_v2_2025_retrospective_comparison.png) · [V2 model card](reports/v2_model_card.md)

<a name="limitations"></a><a name="roadmap"></a>

## Limitations and Next Steps

Sampled public narratives may differ from private intake. Pagination can affect sampling and historical labels can be ambiguous. Credit reporting dominates the sample, while estimates for smaller routed groups are less stable. V2 truncates long inputs to 256 tokens and its softmax scores are uncalibrated.

Future evaluation should test calibration and category-specific policies with operational stakeholders. Real complaint handling would require privacy, security, fairness, audit, monitoring and governance controls. Offline results cannot establish workload reductions or savings.

## Reproduce

<details>
<summary>Environments, notebook order and verification</summary>

1. For V1, use Python 3.11.15 and run `python -m pip install -r requirements.txt`. Run Notebooks 01–05 in sequence. Notebook 06 is the standalone course submission.
2. Follow the [locked validation protocol](reports/2025_validation_protocol.md) for Notebook 07. Preserve the original sample and split when checking the historical benchmark.
3. For V2, install `requirements-v2.txt` in a separate environment and run Notebooks 08–11 in order. Notebooks 10 and 11 require the frozen artifact from Notebook 09.
4. Follow the [local demo guide](docs/local_demo.md) for serving dependencies, unit tests, browser checks and `python -m scripts.verify_v1_parity`. The unit tests use fixtures. Full parity verification requires the original local data, fitted V1 pipeline and reference outputs.

Research data, fitted models and row-level predictions remain Git-ignored. Pinned dependencies cannot guarantee identical results across hardware and operating systems.

</details>

<a name="repository-guide"></a>

## Documentation and Evidence

[Two-page Project Brief](./Complaint_Routing_NLP_Report.pdf) · [Business case](docs/business_case.md) · [Modeling plan](docs/modeling_plan.md) · [V1 model card](reports/model_card.md)

<details>
<summary>Repository guide</summary>

- [Notebooks](notebooks/) cover data preparation, model development and temporal validation.
- [Source](src/) contains ingestion, preprocessing, inference and routing rules.
- [Application](app/) contains FastAPI, synthetic examples and the browser interface.
- [Scripts](scripts/) and [tests](tests/) verify parity and application behavior.
- [Reports](reports/) and [documentation](docs/) contain evaluation protocols, figures, model cards and operational guidance.

</details>
