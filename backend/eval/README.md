# Draft accuracy test

Measures how well the live draft turns a consultation transcript into the
form, and compares AI models on the same test (for example Qwen on Groq
against MedGemma running on this laptop).

It runs the app's real draft code: the same prompt, the same template rules,
the same formulary drug correction. The transcript is fed a few lines at a
time, the way it arrives during a live consultation. Nothing is saved to the
database.

## Run it

From the `backend` folder, with the backend's virtual environment active:

```
python -m eval.run_eval --providers groq,medgemma
```

- `groq` uses `GROQ_API_KEY` and `GROQ_MODEL` from `backend/.env`.
- `medgemma` calls the local OpenAI-compatible server. Defaults:
  `MEDGEMMA_BASE_URL=http://localhost:9379/v1`, `MEDGEMMA_MODEL=medgemma`.
  Set them in `backend/.env` if your LiteRT-LM server differs. If the server
  accepts `response_format`, set `MEDGEMMA_JSON_MODE=true`.

Other options:

```
python -m eval.run_eval --providers medgemma --cases 01,09   # just two cases
python -m eval.run_eval --step 2                              # smaller live steps
```

Each provider makes about 30 model calls of roughly 2,000 tokens each.

## Read the result

`eval/results/<date>_report.md` compares the providers:

- **Field accuracy**: share of expected form fields filled correctly
  (long text fields score by the key facts they contain).
- **Medication accuracy**: drug, strength, timing and duration.
- **Fields filled that nobody said**: the safety number. A Yes/No answered
  from silence counts here. Lower is better; it should be 0.
- **Key terms recognised**: how many of the case's key neurology terms the
  correction layer shows as green chips on the finished form.
- **Unclear terms the doctor must pick**: amber chips raised. Each one is a tap
  for the doctor, so this should stay low.
- **Median time per draft update**: the app redrafts every 30 seconds, so a
  model slower than that falls behind during a consultation.
- **What went wrong**: every field that was not fully right, per case.

The full answers are in `eval/results/<date>_<provider>.json`.

## Test cases

`eval/cases/` holds 10 made-up neurology consultations (Tamil with English
translation, as Soniox delivers it) with the answer a neurologist would sign.
A neurologist should check the expected answers once; edit the JSON to fix any.

To test on real visits, export signed UAT consultations:

```
python -m eval.export_signed --limit 20
python -m eval.run_eval --providers groq,medgemma --include-local
```

These contain real patient conversations. They are written to
`eval/cases_local/`: keep that folder on the hospital machine and do not share
it. The signed form is treated as the right answer, so fields the doctor typed
in without saying them aloud will show as misses.
