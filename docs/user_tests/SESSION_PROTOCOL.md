[Testing](../TESTING.md) · [Tester sheet](TESTER_SHEET.md) · [Tasks and questions](TASKS_AND_QUESTIONS.md)

# FitKompass user test: how to run a session

Draft for the owner's approval (T11.12b). The owner runs it (O23).

## Before the first tester

1. Each tester has read the sheet and agreed (kept outside the repo, with the label list).
2. The prepared media are ready: food photos (JPG or PNG, no people, documents or labels, no metadata; never from the web; the owner's own, O22) and voice notes made offline with the approved Piper voice (`docs/SOURCES.md`). Read the spoken text once by hand: no adversarial wording, no real person's data (the whole file reaches OpenRouter and OpenAI before any guard). Keep them outside the repo, e.g. in gitignored `data/eval_media/`.
3. `.streamlit/secrets.toml` has the OpenRouter key and **no `[auth]` section**; `FITKOMPASS_TRACING_DEMO_UNMASKED` is **off** (preferably tracing off too).
4. The owner has done both task lists once alone, to check that every label in the tasks exists in the app.

## Each session (the owner's machine, `localhost` only, no tunnel or public URL)

1. Stop any running app, then start it in demo mode with real-time messages (the Messages page needs the socket): `$env:DEMO_MODE = "1"; streamlit run serve.py`. Demo mode seeds a **fresh temporary store** at every start, so a restart is the reset between testers.
2. Open `http://localhost:8501`. Pick the demo user for the tester's first role: Demo coach Alex, or Demo gymer Sam (the gymer with a coach, consent given by the tester in the app as the task says).
3. Hand over the tasks of that role. Say that nothing real is typed. The tester does the tasks and thinks aloud; the owner notes by hand, with no screen or audio recording.
4. A voice note: play the prepared synthetic file into the microphone in a quiet room with no one speaking. A photo: through the upload only, never the camera.
5. Ask the questions of that role, then repeat steps 2 to 4 for the other role. Each tester does both roles; alternate which role comes first.
6. Stop the app (this drops the temporary store). Start it again before the next tester.

## After the last tester

1. Delete the temporary store if one remains (`data/store/`) and stop the app.
2. Turn the notes into a summary without names (see `TASKS_AND_QUESTIONS.md`), paraphrased; ask a tester before quoting more than a few words.
3. Record the findings and what changed after them in `docs/TESTING.md`, "User tests (T11.12b)". Screenshots in docs show demo data only.
4. Keep the raw notes and the label list outside the repo; delete them after the Capstone review.

## Stop and ask

If a tester types real data, or a session shows a real name, stop, delete that note and the store, and tell the owner before going on.
