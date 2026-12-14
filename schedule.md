# Schedule and retry plan

**Frequency:** monthly (FAO publishes monthly prices; World Bank updates yearly). Run on the 5th of each month at 03:00 UTC.

**Linux/macOS (cron):**
```
0 3 5 * * cd /path/to/team_XX_egypt_food_price_monitor && .venv/bin/python -m src.download && .venv/bin/python -m src.pipeline >> logs/cron.out 2>&1
```
**Windows (Task Scheduler):** action `C:\path\.venv\Scripts\python.exe`, arguments `-m src.download; if ($LASTEXITCODE -eq 0) { & "C:\path\.venv\Scripts\python.exe" -m src.pipeline }`, start in the project folder, trigger monthly day 5, 03:00. (Or run the two commands in a `.ps1` file scheduled monthly.)

**FAO file in the monthly run.** The FPMA tool is an interactive page. If `fao.download_url` in `config.yaml` is filled, the scheduled `src.download` fetches it by code. If it is empty, step 0 of every monthly run is manual: export the new Egypt file from the tool into `data/raw/incoming/fao_fpma_egypt_prices.csv` (replacing the old one) before the job starts; otherwise the job would register the same old export under a new date.

**Retry plan:** the HTTP session retries 5 times with waits 2, 4, 8, 16, 32 s on 429/5xx. If the download still fails the job stops
**before** touching `data/raw` (raw files are never overwritten: new files get a new dated name, and an existing dated snapshot is reused rather than re-written),
the pipeline keeps using the last good raw snapshot, `logs/pipeline.log` records the failure, and the job is re-tried the next day for 3 days, then the team is e-mailed.
**Dead source:** switch to the equivalent source listed in `reports/source_evaluation.md` and document it there.
**Wikipedia:** the page is downloaded once and cached; later runs read the cache.
