# Amazon Agent MVP

MVP for comparing Amazon marketplace products from customer reviews. The pipeline ingests reviews, extracts aspect sentiment with PyABSA ATEPC, normalizes raw aspect terms into business aspects, and produces Kano/KWIPCA-style product improvement recommendations.

## Pipeline

```text
Review Ingestion
-> PyABSA ATEPC
-> Aspect Normalization
-> Topic Clustering
-> Aspect Aggregation
-> Importance Scoring
-> Kano Classification
-> Competitor Performance Comparison
-> KWIPCA Matrix
-> Agent Report
```

## Review Sources

- `woot`: primary MVP source. Uses Woot's Amazon review JSON endpoint and expands star/sort combinations for more written reviews.
- `unwrangle`: optional provider for Unwrangle's Amazon reviews API. Reads `UNWRANGLE_API_KEY`, `UNWRANGLE_TOKEN`, or `unwrangle_TOKEN`.
- `apify`: optional Apify actor integration. Reads `APIFY_TOKEN`.

Review cache, model checkpoints, cookies, local env files, and generated reports are intentionally ignored by git.

## Setup

PyABSA works best in Python 3.10 for this project.

```bash
python3.10 -m venv .venv310
.venv310/bin/pip install -e '.[model,test]'
```

Optional local secrets go into `.env.local`:

```bash
APIFY_TOKEN=...
UNWRANGLE_API_KEY=...
LLM_PROXY_API_KEY=...
```

## Run The Demo

```bash
python -m amazon_agent.demo_kwipca
```

## Run A Real Comparison

This uses Woot review ingestion, caches fetched reviews, and runs PyABSA on CPU:

```bash
.venv310/bin/python -m amazon_agent.run_real_comparison \
  B09HH8T8XD \
  B0CSZCWVYN \
  --review-source woot \
  --max-reviews 0 \
  --cache-reviews \
  --extractor pyabsa \
  --output-json .cache/amazon_agent/runs/comparison.json
```

To replace the static category rules with an LLM-generated aspect schema, add `--normalization llm`.
The LLM is called once after PyABSA extraction to build a category taxonomy and raw-aspect mapping; the rest of
the pipeline stays deterministic.

```bash
.venv310/bin/python -m amazon_agent.run_real_comparison \
  B09HH8T8XD \
  B0CSZCWVYN \
  --review-source woot \
  --max-reviews 0 \
  --cache-reviews \
  --extractor pyabsa \
  --normalization llm \
  --llm-model deepseek-chat \
  --product-context "Teeth whitening and remineralizing tooth powder oral care products" \
  --output-json .cache/amazon_agent/runs/comparison_llm_normalized.json
```

For a fast smoke run without PyABSA:

```bash
python -m amazon_agent.run_real_comparison \
  B09HH8T8XD \
  B0CSZCWVYN \
  --review-source woot \
  --max-reviews 20 \
  --cache-reviews \
  --extractor fake
```

## Tests

```bash
python -m unittest tests.test_kwipca_pipeline -v
python -m unittest tests.test_competitor_finder -v
```
