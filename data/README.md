# Local Data Directory (Gitignored)

Raw datasets, archives, and runtime SQLite databases in `data/` are excluded from Git by `.gitignore`.

To run `eval/run_eval.py` locally:
1. Extract the Pilot Pack v1.1 archive into `data/pilot_pack/` (or set `PILOT_PACK_DIR` in your environment).
2. Run:
   ```bash
   python eval/run_eval.py --mode rule
   ```

Never commit `ndr_events.jsonl`, `sample_conversations.jsonl`, `pilot_package/`, or any `.db`/`.sqlite` files to a public repository.
