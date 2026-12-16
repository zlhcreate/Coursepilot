# CoursePilot

CoursePilot is a Streamlit app for syllabus-grounded course planning. It uses an API-backed language model to interpret requests and a Python planner to check course and timetable constraints.

## Run locally

1. Create a Python environment and install dependencies.

   ```bash
   python -m pip install -r requirements.txt
   ```

2. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and replace the example value with a newly issued HKUST API key.
3. Start the app.

   ```bash
   streamlit run app.py
   ```

The secrets file is excluded by `.gitignore`. Do not commit API keys.

## Deploy on Streamlit Community Cloud

1. Push this folder to a GitHub repository. Keep the repository private if the syllabus documents should not be public.
2. Create a Streamlit Community Cloud app using this repository, the desired branch, and `app.py` as the entry point.
3. Add the following secret in the app settings, using a newly issued key.

   ```toml
   COURSEPILOT_HKUST_API_KEY = "your-new-api-key"
   ```

The app reads syllabus documents from `knowledge/`. Generated course data, logs, and embedding caches are excluded from Git and can be rebuilt by the app.
