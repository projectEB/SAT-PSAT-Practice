# PrepMaster AI — sat-practice-gemini

🔧 **Overview**

PrepMaster AI is a lightweight SAT/PSAT practice application combining a Streamlit UI with a small SQLAlchemy-powered SQLite backend. It ingests question data from JSON sources, normalizes and stores questions, and provides practice drills and full test simulations with basic analytics and optional generative-AI insights (Gemini API).

---

## Architecture ✅

- Frontend/UI: `app.py` (Streamlit) — main interactive application where users log in, take drills/tests, and view dashboard analytics.
- Backend models & persistence: `backend/` (SQLAlchemy models + `backend/database.py`) using SQLite (`sat_prep.db`).
- Importer: utilities that fetch questions from configured JSON endpoints and insert them into the DB with stable `source_id` hashes.
- External services: Gemini (Generative AI) for optional answer explanations and three configuration values read from `.env`:
  - `GEMINI_API_KEY` — API key for the Gemini model (if present).
  - `JSON_SOURCE_URL` — primary JSON source for question imports.
  - `ENGLISH_SOURCE_URL` — optional PineSAT-like endpoint for additional English questions.

---

## Data model (summary) 📚

- User (`backend.models.User`)
  - id, username, hashed_password, is_admin, created_at
  - Relationship: `attempts` (Attempt entries for the user)

- MathQuestion (`backend.models.MathQuestion`)
  - id, source_id (unique hash), exam_type (SAT/PSAT), year
  - question_text, choices_json, correct_answer, explanation, passage_text

- EnglishQuestion (`backend.models.EnglishQuestion`)
  - id, source_id, exam_type, year, question_text, choices_json, correct_answer, explanation
  - passage_id -> `passages` (Passage table for deduplicated passages)

- Passage (`backend.models.Passage`)
  - id, text (unique)

- PracticeTestLink (`backend.models.PracticeTestLink`)
  - Links question source IDs into tests and modules: test_number, module_number, question_source_id

- Attempt (`backend.models.Attempt`)
  - user_id, question_id, selected_answer, is_correct, mode, subject, timestamp

Notes:
- Questions are indexed by a content-based hash (`source_id`) computed from prompt + choices + passage + correct answer to avoid duplicates when importing.

---

## Core functionality ✨

- Importing & syncing questions
  - The importer reads JSON (primary and supplemental) and maps nested/varied JSON structures into the canonical models.
  - It creates `PracticeTestLink` entries when the JSON supplies practice tests with modules.

- Practice & Quiz Flow
  - Support for full test (modules M1–M4) and random drills.
  - Keeps per-test state in Streamlit session state; stores user Attempts in DB.

- AI insights (optional)
  - If `GEMINI_API_KEY` is set, the app will call the Gemini model to produce short insights/explanations for answers.
  - If the key is missing, the app degrades gracefully and shows a message "AI unavailable (no API key)."

---

## Running locally 🏃

1. Create a Python venv and install deps (we use the `pyproject.toml` to declare deps):

   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install --upgrade pip
   pip install -r requirements.txt    # OR use your preferred installer

2. Add a `.env` file in the project root with the following (example):

   GEMINI_API_KEY=your_key_here
   JSON_SOURCE_URL=https://api.jsonsilo.com/public/....
   ENGLISH_SOURCE_URL=https://pinesat.com/api/questions

3. Launch the app (Streamlit UI):

   streamlit run app.py

4. (Optional) Use the importer to seed the DB from JSON:

   python -m backend.importer path/to/questions.json

---

## Notes & best practices ⚠️

- **Security**: Do not commit secrets. `.env` is used for local configuration. Ensure production secrets use a secure secret store.
- **DB backups**: SQLite DB (`sat_prep.db`) holds your practice data — back it up before major changes.
- **Extensibility**: The importer is resilient to minor schema differences in JSON sources — extend the normalization logic if you integrate new sources.

---

## Development / Troubleshooting 🔧

- If the AI is not working: ensure `GEMINI_API_KEY` is set and valid; otherwise the app will default to offline behavior.
- To clear the DB and re-import: remove the SQLite file and re-run the importer.

---

If you'd like, I can also add a small ASCII architecture diagram, update the `pyproject.toml` with a `scripts` section for `start` commands, or add GitHub Actions to run basic tests and linting. ✅
