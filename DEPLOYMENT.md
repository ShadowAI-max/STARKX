# STARKX deployment guide

## Current release shape

STARKX is a Streamlit research dashboard. It is browser-accessible and has responsive layout rules, but it is **not a native app or a verified installable PWA**.

The default independent data mode uses Yahoo Finance `GC=F` (COMEX gold futures) as a free proxy. It is not broker spot XAUUSD and is not guaranteed real-time. The legacy MT5 mode requires a compatible local terminal and is not suitable for a hosted cloud deployment.

## Deploy with Streamlit Community Cloud

The repository is already structured for Streamlit Community Cloud:

- Repository: `ShadowAI-max/STARKX`
- Branch: `main`
- Entrypoint: `app/main.py`
- Python: `3.12`
- Dependencies: root `requirements.txt`
- Streamlit configuration: `.streamlit/config.toml`

1. Sign in to Streamlit Community Cloud using the GitHub account that has **admin** access to this repository.
2. Connect GitHub. For this private repository, authorize access to private repositories when prompted.
3. Create an app and select `ShadowAI-max/STARKX`, branch `main`, and file path `app/main.py`.
4. In Advanced settings, select Python 3.12.
5. Leave Secrets empty for the default Independent Gold mode. It does not require broker credentials or API keys.
6. Deploy and wait for the build to complete.
7. Open the generated `.streamlit.app` URL. Confirm the page loads, select Independent Gold, and manually run analysis.
8. Confirm that the dashboard clearly identifies the `GC=F` futures proxy and shows a data-unavailable/stale state if the provider cannot supply valid fresh data.

Streamlit's official deployment instructions: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy

Private repository access requirements: https://docs.streamlit.io/deploy/streamlit-community-cloud/get-started/connect-your-github-account

## Important deployment boundaries

- Deployment is **not complete** until a user with the required GitHub/Streamlit account permissions performs the authorization and the live URL passes the smoke checks above.
- Do not add MT5 passwords, broker account identifiers, or other credentials to GitHub files.
- Do not configure broker credentials in the hosted app. The legacy MT5 adapter expects a local terminal.
- Do not describe the hosted futures proxy as exact spot XAUUSD or verified broker pricing.
- Community Cloud is a free hosting option, but availability, resource limits, and service terms can change.
- A hosted Streamlit page is not proof of native installation or PWA support.

## Local run

From the repository root:

```bash
python -m pip install -r requirements.txt
streamlit run app/main.py
```

Run the same checks used by CI:

```bash
python -m compileall -q analysis app config intelligence tests
python -m pytest -q tests
```
